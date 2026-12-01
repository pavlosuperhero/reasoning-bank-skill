"""Replay three retrieval policies on a frozen synthetic set; Python 3.9+."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
from statistics import median
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parent
STOP = set("a an the does did to with for on in when which is and if its this of as should after from at it two what we".split())
WEIGHTS = dict(scope=2.2, paths=4, symbols=4.5, claim=2.5, trigger=3,
               observation=1.1, cause=1, action=1.4, verification_and_limits=.8)


def load(name):
    return [json.loads(line) for line in (ROOT / name).read_text().splitlines()]


def words(value):
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    return [w for w in re.findall(r"[^\W_]+", value.casefold()) if w not in STOP]


def paths(record):
    return [source["path"] for source in record["sources"] if "path" in source]


def compact(record):
    body = record.get("claim") or " ".join(record[k] for k in
        ("observation", "action", "verification_and_limits"))
    return f'{record["id"]} [{record["scope"]}, {record["status"]}] {body} ({"; ".join(paths(record))})'


def budget(records):
    chosen = []
    size = 0
    for r in records:
        cost = len(compact(r)) + bool(chosen)
        if len(chosen) < 3 and size + cost <= 1800:
            chosen.append(r)
            size += cost
    return chosen


class Corpus:
    def __init__(self, records):
        self.records = records
        self.by_id = {r["id"]: r for r in records}
        self.fields = {}
        lengths, self.df = Counter(), Counter()
        for r in records:
            raw = dict(r, paths=" ".join(paths(r)), symbols=" ".join(r.get("symbols", [])),
                       cause=r.get("cause", {}).get("explanation", ""))
            fields = {f: Counter(words(raw.get(f, ""))) for f in WEIGHTS}
            self.fields[r["id"]] = fields
            for f, counts in fields.items():
                lengths[f] += sum(counts.values())
            self.df.update(set().union(*fields.values()))
        self.average = {f: (n / len(records) or 1) for f, n in lengths.items()}

    def bm25(self, fields, query):
        score = 0.
        for term, weight in query.items():
            freq = sum(WEIGHTS[f] * counts[term] /
                       (.25 + .75 * sum(counts.values()) / self.average[f])
                       for f, counts in fields.items() if counts[term])
            df = self.df[term]
            idf = math.log1p((len(self.records) - df + .5) / (df + .5))
            score += weight * idf * 2.2 * freq / (1.2 + freq)
        return score

    def nominate(self, arm, case):
        terms = Counter(words(case["task"]))
        query = terms.copy()
        for channel, weight in (("paths", 3.5), ("symbols", 4), ("trigger_hints", 1.5)):
            for term in words(" ".join(case.get(channel, []))):
                query[term] += weight
        rows = []
        for r in self.records:
            fields = self.fields[r["id"]]
            path = len(set(paths(r)).intersection(case.get("paths", [])))
            symbol = len(set(r.get("symbols", [])).intersection(case.get("symbols", [])))
            if arm == "extended":
                common = len(set(terms).intersection(set().union(
                    fields["scope"], fields["claim"], fields["trigger"])))
                if path or symbol or common >= 2:
                    rows.append(((-path, -symbol, -common, r["id"]), r))
            elif r["status"] not in {"invalid", "superseded"} and not r.get("superseded_by"):
                basename = {Path(p).name for p in paths(r)}
                base_hits = len(basename.intersection(Path(p).name for p in case.get("paths", [])))
                score = self.bm25(fields, query) + 10 * path + 2 * base_hits + 8 * symbol
                if score >= 2:
                    rows.append(((-score, -path, r["status"] != "active", r["id"]), r))
        rows.sort(key=lambda item: item[0])
        if arm == "bm25" and rows:
            cutoff = .40 * -rows[0][0][0]
            return [r for key, r in rows if -key[0] >= cutoff][:3]
        return [r for _, r in rows][:6]

    def replay(self, arm, case):
        candidates = self.nominate(arm, case)
        blocked = set().union(*(case.get(k, []) for k in
            ("changed", "unavailable", "version_mismatch", "trigger_absent")))
        # These fixture flags stand in for inspecting evidence in the worktree.
        eligible = {r["id"] for r in self.records
                    if r["scope"] == case["scope"]
                    and r["status"] in {"active", "verified_on_fixtures"}
                    and not r.get("superseded_by") and r["id"] not in blocked}
        individual = [r for r in candidates if r["id"] in eligible]
        # Both reports recognize exclusive key/value contradictions (store-wide lookup).
        values = {}
        for rid in eligible:
            r = self.by_id[rid]
            if "conflict_key" in r:
                values.setdefault(r["conflict_key"], set()).add(r["conflict_value"])
        compatible = {rid for rid in eligible
                      if len(values.get(self.by_id[rid].get("conflict_key"), ())) <= 1}
        if arm == "extended":
            # Store-wide cannot_link check (independent of retrieval top-k).
            cannot_blocked = set()
            for rid in compatible:
                for partner in self.by_id[rid].get("cannot_link", ()):
                    if partner in compatible:
                        cannot_blocked.add(rid)
                        cannot_blocked.add(partner)
            compatible -= cannot_blocked

            # Store-wide acyclic depends_on and complete must_link closure.
            while True:
                grounded = set()
                while True:
                    additions = {rid for rid in compatible - grounded
                                 if set(self.by_id[rid].get("depends_on", ())) <= grounded}
                    if not additions:
                        break
                    grounded.update(additions)
                incomplete_must = {
                    rid for rid in grounded
                    if not (set(self.by_id[rid].get("must_link", ())) <= grounded)
                }
                if not incomplete_must:
                    compatible = grounded
                    break
                compatible = grounded - incomplete_must
        final = [r for r in individual if r["id"] in compatible]
        return [budget(stage) for stage in (candidates, individual, final)]


def report(stages, cases, stage):
    tp = fp = missing = abstain = chars = possible = 0
    for records, case in zip(stages, cases):
        wanted = set(case["relevant" if stage == "rank" else "expected"])
        got = {r["id"] for r in records}
        tp += len(got & wanted)
        fp += len(got - wanted)
        missing += len(wanted - got)
        possible += bool(wanted)
        abstain += bool(wanted and not got)
        chars += len("\n".join(map(compact, records)))
    return (f"precision={tp}/{tp+fp} recall={tp}/{tp+missing} "
            f"incorrect={fp}/{tp+fp} empty_on_answerable={abstain}/{possible} "
            f"attachment_chars={chars}/{len(cases)} queries")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--details", action="store_true")
    args = parser.parse_args()
    records, cases = load("records.jsonl"), load("cases.jsonl")
    corpus = Corpus(records)
    baseline = {c["name"]: c for c in load("baseline.jsonl")}
    for arm in ("aider", "bm25", "extended"):
        results = []
        for c in cases:
            if arm == "aider":
                b = baseline[c["name"]]
                stages = [budget([corpus.by_id[i] for i in b[key]]) for key in ("rank", "final")]
            else:
                stages = corpus.replay(arm, c)
            if args.details:
                print(arm, c["name"], [[r["id"] for r in stage] for stage in stages])
            results.append(stages)
        labels = ("rank", "final") if arm == "aider" else ("rank", "individual", "final")
        for label, stage in zip(labels, zip(*results)):
            print(arm, label, report(stage, cases, label))
        if arm == "aider":
            continue
        cold, warm = [], []
        for _ in range(20):
            for c in cases:
                start = perf_counter_ns()
                Corpus(load("records.jsonl")).replay(arm, c)
                cold.append((perf_counter_ns() - start) / 1e6)
                start = perf_counter_ns()
                corpus.replay(arm, c)
                warm.append((perf_counter_ns() - start) / 1e6)
        print(f"{arm} median ms/query cold={median(cold):.3f} warm={median(warm):.3f} n={len(warm)}")


if __name__ == "__main__":
    main()
