"""Tests for corpus/banned-phrases.yaml — the shipped rules themselves.

test_measure_gate.py covers the scanner's behavior with small ad-hoc
corpora; this module scans with the REAL corpus file, because the thing
under test is what the shipped entries do to real sentences: a literal
sense (a game title, a filename character, a planting style, food texture)
must pass, and the cliche the entry bans must still flag.

Unit-level checks import the module directly (same style as
test_measure_gate.py); the tier and case-sensitivity checks shell out,
because the JSON report is what the gate hook and the pass readers see.

Run: python3 -m unittest discover tests -v
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
MEASURE_PATH = os.path.join(HERE, "..", "plugin", "scripts", "respeak-measure.py")
CORPUS_PATH = os.path.join(HERE, "..", "plugin", "corpus", "banned-phrases.yaml")

_spec = importlib.util.spec_from_file_location("respeak_measure", MEASURE_PATH)
assert _spec is not None and _spec.loader is not None
rm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rm)

CORPUS = rm.load_yaml(CORPUS_PATH)


def write_tmp(text, suffix=".md"):
    f = tempfile.NamedTemporaryFile(mode="w", suffix=suffix, delete=False)
    f.write(text)
    f.close()
    return f.name


def run_measure(args, stdin=None):
    return subprocess.run(
        [sys.executable, MEASURE_PATH] + args,
        input=stdin, capture_output=True, text=True,
    )


def rules_hit(text):
    """Every rule the shipped corpus flags in one sentence, as the scanner
    sees it (exempt spans stripped first, like measure() does)."""
    hits = rm.scan_doc(rm.strip_exempt(text), CORPUS, [])
    return {h["rule"] for sev in hits for h in hits[sev]}


def entry_for(pattern):
    for cat in CORPUS["categories"].values():
        for e in cat["entries"]:
            if e.get("pattern") == pattern or e.get("phrase") == pattern:
                return e
    raise AssertionError("no corpus entry for %r" % pattern)


# rule -> (sentences whose sense is literal, sentence that is the cliche).
# Every literal sentence here is one a 2026-09-21 site pass met on a real
# family page, or the sense named in the entry's comment.
LITERAL_SENSES = {
    r'\bsymphony of\b': (
        ["Castlevania: Symphony of the Night sits on the PS1 shelf.\n"],
        "The release notes read like a symphony of moving parts.\n",
    ),
    r'\bshowcas(e|es|ed|ing)\b': (
        ["The Character Showcase panel is what Enka.Network reads.\n",
         "Turn on the in-game showcase before the account is scanned.\n"],
        "This page showcases the range of the catalog.\n",
    ),
    r'\bseamless(ly)?\b': (
        ["The Seamless HD Project replaces the Resident Evil 2 backgrounds.\n",
         "Seamless HD ships as a texture pack for the PC release.\n"],
        "The two tools work seamlessly together on every run.\n",
    ),
    r'\bunderscor(e|es|ed|ing)\b': (
        ["The true filename uses a hyphen, not underscore, and lowercase with.\n",
         "Use the underscore character between the two words.\n",
         "There is an underscore in the name of every episode file.\n"],
        "These numbers underscore the risk of a second outage.\n",
    ),
    r'\bjourney\b': (
        ["Dragon Quest VIII: Journey of the Cursed King runs on the PS2.\n"],
        "The journey to a working build took four weekends.\n",
    ),
    r'\bindelible( mark)?\b': (
        ["The Indelible Coterie banner returns in version 2.4.\n"],
        "The release left an indelible mark on the whole team.\n",
    ),
    'tapestry': (
        ["The alley bed holds a sempervivum tapestry of twenty-three rosettes.\n",
         "A tapestry lawn replaces turf with low creeping plants.\n",
         "The tapestry hedge mixes beech and hornbeam in one line.\n"],
        "The report weaves a rich tapestry of half-finished ideas.\n",
    ),
    'crisp': (
        ["Rest the bird ten minutes, uncovered to keep skin crisp.\n",
         "Just-picked cukes ferment far crisper than store ones.\n",
         "Leaf scorch shows as crisped margins on the south side.\n",
         "We walked at dawn in crisp air with frost on the deck.\n"],
        "The summary is crisp and the argument is clear.\n",
    ),
}


class TestLiteralSenseExceptions(unittest.TestCase):
    """Each entry's `exceptions:` clear the literal sense without retiring
    the rule. The false positives come from the 2026-09-21 site pass."""

    def test_literal_sense_passes(self):
        for rule, (literals, _) in LITERAL_SENSES.items():
            for sentence in literals:
                with self.subTest(rule=rule, sentence=sentence.strip()):
                    self.assertNotIn(rule, rules_hit(sentence))

    def test_cliche_still_flags(self):
        for rule, (_, cliche) in LITERAL_SENSES.items():
            with self.subTest(rule=rule, sentence=cliche.strip()):
                self.assertIn(rule, rules_hit(cliche))

    def test_every_exempted_entry_documents_its_exceptions(self):
        """A bare exception is a rule nobody can review: each of these
        entries carries a comment naming the page or sense behind it, and
        the YAML loader drops comments, so this checks the raw text."""
        with open(CORPUS_PATH, encoding="utf-8") as f:
            raw = f.read()
        for rule in LITERAL_SENSES:
            with self.subTest(rule=rule):
                self.assertIn(rule, raw)
                start = raw.index(rule)
                body = raw[start:start + 1200]
                self.assertIn("exceptions:", body)
                self.assertIn("#", body[body.index("exceptions:"):])

    def test_error_sense_passes_the_gate_end_to_end(self):
        """The unit checks above read the buckets; this one pins the exit
        code the gate hook acts on, for an error-severity entry."""
        literal = run_measure(["-", "--corpus", CORPUS_PATH, "--fail-on", "error"],
                              stdin=LITERAL_SENSES[r'\bsymphony of\b'][0][0])
        self.assertEqual(literal.returncode, 0, literal.stdout + literal.stderr)
        cliche = run_measure(["-", "--corpus", CORPUS_PATH, "--fail-on", "error"],
                             stdin=LITERAL_SENSES[r'\bsymphony of\b'][1])
        self.assertEqual(cliche.returncode, 1, cliche.stdout + cliche.stderr)


class TestFormatTellDensityTier(unittest.TestCase):
    """Thematic breaks and curly quotes are generator and publisher output,
    so they count against the density budget instead of per occurrence."""

    DOC = ("# Page\n\nOne plain sentence of prose here.\n\n---\n\n"
           "The reviewer said \u201chello\u201d on Monday.\n\n---\n")

    def setUp(self):
        self.doc = write_tmp(self.DOC)

    def tearDown(self):
        os.unlink(self.doc)

    def report(self):
        r = run_measure([self.doc, "--corpus", CORPUS_PATH, "--json"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)[0]

    def test_both_rules_land_in_the_density_bucket(self):
        d = self.report()
        density = {h["rule"]: h["count"] for h in d["detail"]["density"]}
        self.assertEqual(density.get(r'^-{3,}$'), 2)
        self.assertEqual(density.get('[\u201c\u201d]'), 2)

    def test_neither_rule_counts_as_a_warn_hit(self):
        d = self.report()
        warn = {h["rule"] for h in d["detail"]["warn"]}
        self.assertNotIn(r'^-{3,}$', warn)
        self.assertNotIn('[\u201c\u201d]', warn)
        self.assertEqual(d["warn_hits"], 0)

    def test_they_reach_the_density_budget(self):
        d = self.report()
        self.assertEqual(d["density_hits"], 4)
        self.assertEqual(d["budgets"]["warn_phrases_per_1000_words"]["value"],
                         d["density_per_1000_words"])

    def test_the_entries_declare_the_tier(self):
        self.assertEqual(entry_for(r'^-{3,}$').get("tier"), "density")
        self.assertEqual(entry_for('[\u201c\u201d]').get("tier"), "density")


def scanner_reads_case_sensitive():
    """True when the scanner honors a per-entry case_sensitive: true. The
    corpus declares the key before the scanner supports it (two branches),
    so the behavior checks below skip until both are merged."""
    corpus = write_tmp("categories:\n  x:\n    entries:\n"
                       "      - {pattern: '\\bFoo\\b', severity: error, case_sensitive: true}\n",
                       suffix=".yaml")
    try:
        r = run_measure(["-", "--corpus", corpus, "--fail-on", "error"],
                        stdin="the foo value is read once per run\n")
        return r.returncode == 0
    finally:
        os.unlink(corpus)


CASE_SENSITIVE_READY = scanner_reads_case_sensitive()
STOCK_NAMES = r'\b(Lyra|Eira|Jaxon|Elias)\b'


class TestCaseSensitiveStockNames(unittest.TestCase):
    """LYRA is a pencil brand on a real household page, and exceptions
    compile with re.I, so only case-sensitive matching separates the brand
    from the invented-character name."""

    def test_entry_declares_case_sensitive(self):
        self.assertIs(entry_for(STOCK_NAMES).get("case_sensitive"), True)

    @unittest.skipUnless(CASE_SENSITIVE_READY,
                         "scanner has no case_sensitive support yet (measure branch)")
    def test_brand_spelling_passes(self):
        self.assertNotIn(STOCK_NAMES, rules_hit("Two LYRA colored pencils sit in the drawer.\n"))

    @unittest.skipUnless(CASE_SENSITIVE_READY,
                         "scanner has no case_sensitive support yet (measure branch)")
    def test_invented_name_still_flags(self):
        self.assertIn(STOCK_NAMES, rules_hit("Lyra opened the door and read the map.\n"))


# rule -> (sentences in the ledger idiom, sentences whose sense is literal).
# The owner asked for "no longer held", "held by", "held until", "pays for
# it" and "stays with the" on 2026-12-01; research/sources/ledger-idiom.md
# measured them and their kin and gives these eleven. The first idiom line
# of each is that file's invented sample; the literal lines cover each of
# the entry's exception lists, one or more lines per list. Each exception
# names the phrase it excuses (the subject before the verb, or its object),
# so a word elsewhere in the sentence excuses nothing (LEDGER_OVERMATCH).
LEDGER_IDIOM = {
    r'\bno longer held\b': (
        ["The review is no longer held.\n",
         "The push is no longer held, so the row goes out tonight.\n"],
        ["The mutex is no longer held.\n",                              # locks
         "The key is no longer held once the process exits.\n"],       # runtime
    ),
    r'\bheld by\b': (
        ["The rule is held by a single test.\n",
         "Each open question is held by the coordinator's sitting.\n"],
        ["The job is held by the queue's key.\n",                      # runtime
         "The spinlock is held by the second goroutine.\n",            # locks
         "The meeting was held by the city council on Monday.\n",      # events
         "Most of the shares are held by two pension funds.\n"],       # assets
    ),
    r'\bheld (until|back)\b': (
        ["The release is held back until the audit.\n",
         "Every write is held until the review is ruled.\n"],
        ["The suspect was held until trial.\n",                        # custody
         "The spinlock is held until the handler returns.\n",          # locks
         "The signal is held back until the handler returns.\n",       # runtime
         "Press the button and keep it held until the light blinks.\n",  # press
         "She held back her tears until the car pulled away.\n",       # tears
         "He kept his breath held until the diver surfaced.\n"],       # breath
    ),
    r'\bheld for\b': (
        ["The change is held for the owner.\n"],
        ["He was held for questioning.\n",                             # questioning
         "The crew was held for ransom off the coast.\n",              # ransom
         "The lease is held for thirty seconds at most.\n",            # locks
         "The connection is held for the length of the request.\n",    # runtime
         "The suspect was held for two days in jail.\n",               # custody
         "The conference is held for three days each spring.\n",       # events
         "The same held for the second sample.\n"],                    # was true for
    ),
    r'\bheld to\b': (
        ["Each message is held to the style rules.\n"],
        ["The board was held to account.\n",
         "The champion was held to a draw in the final.\n",
         # review 1, F6: an event held to do something, a bound, a place,
         # a number, a person's principles
         "The vote was held to decide the leadership.\n",
         "The temperature was held to within one degree.\n",
         "The ceremony was held to honour the veterans.\n",
         "Costs were held to a minimum.\n",
         "The poster was held to the wall with tape.\n",
         "A referendum was held to settle the question.\n",
         "The match was held to raise money for charity.\n",
         "Speeds are held to 30 km/h in the town.\n",
         "He held to his principles throughout.\n",
         "The meeting was held to discuss the budget.\n"],
    ),
    r'\b(pays|paid)\b': (
        ["Every request pays for the whole file.\n",
         "That check is paid by every build that runs it.\n"],
        ["She paid the invoice.\n",                                    # money
         "He owes interest, so he paid the loan early.\n",             # money
         "He paid close attention to the logs.\n",                     # attention
         "The long week paid off in the end.\n",                       # pay off
         "They got paid on Friday.\n",                                 # get paid
         "She paid the plumber in full.\n",                            # review 1, O3
         "The rent was paid on time.\n"],                              # money paid
    ),
    r'\bstay(s|ed)? with (the|its|their|whoever)\b': (
        ["The final call stays with the lead.\n",
         "The record stays with whoever opened it.\n"],
        ["The marker stays with the text around it.\n",                # editor
         "She stays with the children while their parents travel.\n",  # people
         "He stayed with their grandparents for the summer.\n"],       # people
    ),
    r'\b(owes|owed)\b': (
        ["A second review is owed.\n",
         "The draft owes a final proofread.\n"],
        ["He owes the bank money.\n",                                  # money
         "The landlord is owed three months of rent.\n"],              # money
    ),
    r'\b(rides|riding|rode)\b': (
        ["The small fix rides the next release.\n"],
        ["He rode his bike along the river.\n",
         "She rides a horse on weekends.\n"],
    ),
    r'\b(lands|landed)\b': (
        ["The patch lands after the freeze.\n",
         "The row landed, so the install can start.\n"],
        ["The plane landed late.\n",                                   # aircraft
         "She landed a job at the studio.\n"],                         # landed a job
    ),
    r'\breads as\b': (
        ["An empty file reads as a pass.\n"],
        ["The clause reads as follows.\n"],
    ),
}

# rule -> idiom sentences a software word elsewhere in the sentence once
# excused (review 1, F1 to F5; review 2, F1 and F2): each must flag.
LEDGER_OVERMATCH = {
    r'\b(lands|landed)\b': [
        "The control-plane fix lands after the freeze.\n",
        "The bump in flight lands after the corpus.\n",
        "The pilot lands next week.\n",
        "The data plane change landed on main.\n"],
    r'\b(rides|riding|rode)\b': [
        "The small fix rides the next release train.\n",
        "The event-bus patch rides the next release.\n",
        "The second wave of fixes rides the next tag.\n",
        "The change lifts the cap and rides the next release.\n"],
    r'\b(owes|owed)\b': [
        "The row owes a credit line to the research.\n",
        "A second review is owed on the ticket.\n",
        "Each card on the board owes one more pass.\n",
        # review 2, F1: a payee counts only when it is plainly a person.
        "The module owes its workers a drain step.\n"],
    r'\b(pays|paid)\b': [
        "Every ticket pays for the whole context.\n",
        "The change pays for itself in the areas of interest.\n",
        "The hook pays for $PATH lookups on every turn.\n",
        # review 2, F1: workers and drivers are software words too.
        "Each request pays for the extra workers.\n",
        "The patch pays for the slower drivers.\n"],
    r'\bstay(s|ed)? with (the|its|their|whoever)\b': [
        "The final call stays with the lead, who edits the text.\n",
        "The decision stays with the owner, not the characters in the plot.\n"],
    r'\bheld by\b': [
        "The key rule is held by a single test.\n",
        "The decision is held by the owner under load.\n"],
    r'\bheld for\b': [
        "The change is held for the owner while the job runs.\n",
        "The question is held for the owner, a key decision.\n",
        # review 2, F2: a poll is a runtime's loop, not an event held.
        "The poll is held for the next tick.\n"],
    r'\bheld (until|back)\b': [
        "The row is held until the owner reads the memory file.\n",
        "The release is held back until the writers sign off.\n",
        "The deploy is held until the trigger fires.\n"],
    r'\bheld to\b': [
        "Each message is held to the voice rules.\n",
        # review 2, F2: an event counts only when held to do something.
        "Each match is held to the same budget.\n"],
    r'\breads as\b': [
        "An empty gate reads as a pass.\n"],
}


class TestLedgerIdiom(unittest.TestCase):
    """The bookkeeping register (holding, owing, paying, riding, landing)
    flags at density as possibly overused, and its literal senses pass."""

    def category(self):
        cats = CORPUS["categories"]
        self.assertIn("ledger_idiom", cats)
        return cats["ledger_idiom"]

    def test_the_category_loads_with_the_schema(self):
        rm.validate_corpus(CORPUS, CORPUS_PATH)
        cat = self.category()
        self.assertTrue(cat.get("note"))
        rules = [e.get("pattern") or e.get("phrase") for e in cat["entries"]]
        self.assertEqual(sorted(rules), sorted(LEDGER_IDIOM))

    def test_each_entry_is_a_density_warn_of_the_owner(self):
        for e in self.category()["entries"]:
            with self.subTest(rule=e.get("pattern")):
                self.assertEqual(e.get("severity"), "warn")
                self.assertEqual(e.get("tier"), "density")
                self.assertEqual(e.get("provenance"), "owner-preference")
                self.assertTrue(e.get("fix"))

    def test_patterns_are_re2_safe(self):
        """No lookaround and no backreference, as the file's header asks."""
        for e in self.category()["entries"]:
            for rx in [e.get("pattern", "")] + list(e.get("exceptions") or []):
                with self.subTest(regex=rx):
                    for bad in ("(?=", "(?!", "(?<=", "(?<!", "(?P=", "\\1", "\\2"):
                        self.assertNotIn(bad, rx)

    def test_the_idiom_flags(self):
        for rule, (idioms, _) in LEDGER_IDIOM.items():
            for sentence in idioms:
                with self.subTest(rule=rule, sentence=sentence.strip()):
                    self.assertIn(rule, rules_hit(sentence))

    def test_the_literal_sense_passes(self):
        for rule, (_, literals) in LEDGER_IDIOM.items():
            for sentence in literals:
                with self.subTest(rule=rule, sentence=sentence.strip()):
                    self.assertNotIn(rule, rules_hit(sentence))

    def test_a_hit_counts_at_density_not_per_hit(self):
        text = rm.strip_exempt(LEDGER_IDIOM[r'\bheld by\b'][0][0])
        hits = rm.scan_doc(text, CORPUS, [])
        self.assertIn(r'\bheld by\b', {h["rule"] for h in hits["density"]})
        self.assertNotIn(r'\bheld by\b', {h["rule"] for h in hits["warn"]})

    def test_every_exception_is_documented(self):
        """The loader drops comments, so this reads the raw text: each
        entry with exceptions carries a comment naming the literal sense."""
        with open(CORPUS_PATH, encoding="utf-8") as f:
            raw = f.read()
        block = raw[raw.index("  ledger_idiom:"):]
        for e in self.category()["entries"]:
            if not e.get("exceptions"):
                continue
            rule = e["pattern"]
            with self.subTest(rule=rule):
                body = block[block.index(rule):]
                nxt = body.find("- pattern:", 1)
                body = body if nxt == -1 else body[:nxt]
                self.assertIn("exceptions:", body)
                self.assertIn("#", body[body.index("exceptions:"):])

    def raw_block(self):
        with open(CORPUS_PATH, encoding="utf-8") as f:
            raw = f.read()
        return raw[raw.index("  ledger_idiom:"):]

    def test_lands_is_marked_a_term_of_art(self):
        """`lands` is a software term of art: its comment says so, and that
        it flags at density only."""
        block = self.raw_block()
        body = block[block.index(r"'\b(lands|landed)\b'"):]
        body = body[:body.find("- pattern:", 1)]
        self.assertIn("term of art", body)
        self.assertIn("density", body)

    def test_the_category_cites_its_sources(self):
        """The note's claim (no published catalogue lists the register; its
        nearest kin are copula avoidance and excess style verbs) is cited."""
        header = self.raw_block().split("    entries:")[0]
        for url in ("https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing",
                    "https://arxiv.org/abs/2406.07016",
                    "research/sources/ledger-idiom.md"):
            with self.subTest(url=url):
                self.assertIn(url, header)
        note = self.category()["note"]
        self.assertIn("copula", note)
        self.assertIn("style verbs", note)


    def test_a_software_word_elsewhere_excuses_nothing(self):
        """Review 1, F1 to F5, and review 2: each exception names its phrase."""
        for rule, sentences in LEDGER_OVERMATCH.items():
            for sentence in sentences:
                with self.subTest(rule=rule, sentence=sentence.strip()):
                    self.assertIn(rule, rules_hit(sentence))

    def test_no_longer_held_by_counts_once(self):
        """Review 1, F7: one phrase, one hit against the density budget."""
        for sentence in ("The view is no longer held by most critics.\n",
                         "The record is no longer held by the Soviet team.\n"):
            with self.subTest(sentence=sentence.strip()):
                hit = rules_hit(sentence)
                self.assertIn(r'\bno longer held\b', hit)
                self.assertNotIn(r'\bheld by\b', hit)

    def test_the_base_forms_stay_out(self):
        """Review 1, O4: "owe" and "ride" stay out, as "pay" does: the noun
        "a ride" and "owe you an apology" are ordinary English."""
        ledger = {e["pattern"] for e in self.category()["entries"]}
        for sentence in ("He gave his friend a ride home.\n",
                         "I owe you an apology.\n",
                         "We pay the overhead once.\n"):
            with self.subTest(sentence=sentence.strip()):
                self.assertEqual(rules_hit(sentence) & ledger, set())


if __name__ == "__main__":
    unittest.main()
