"""Portable, offline decision reports. No raw tasks, answers or tool arguments."""

from collections import defaultdict
from html import escape
from xml.etree import ElementTree as ET

from .release import markdown
from .storage import save


def _note(report):
    notes = []
    if report["split"] != "test":
        notes.append("Advisory split. Only a test comparison can inform a release.")
    if report["provenance"]["format"] == "external_jsonl":
        notes.append("External JSONL. The environment and revision are unverified.")
    if report["dataset_warnings"]:
        notes.append("Review input collisions in the dataset summary.")
    if report["prior_cases"]:
        notes.append(
            f"{report['prior_cases']} cases share prior identities. Treat these as regression evidence."
        )
    if report["provenance"].get("reconciled"):
        notes.append("Includes reconciled attempts. Check the local journals for reviewers.")
    return notes


def summary(report):
    lines = [markdown(report), f"Dataset `{report['dataset_hash']}` · {report['split']}", ""]
    lines.extend("- " + note for note in _note(report))
    lines.extend(
        [
            "",
            "## Paired outcomes",
            "",
            "| Slice | Attempts | Baseline passed | Candidate passed | Fixed | Regressed | Unknown | All passed families (candidate) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for name, item in [("All observations", report["impact"]), *report["slices"].items()]:
        lines.append(
            f"| {name} | {item['attempts']} | {item['baseline_passed']} | {item['candidate_passed']} | {item['fixed']} | {item['regressed']} | {item['unknown_attempts']} | {item['candidate_families_all_passed']}/{item['families']} |"
        )
    return "\n".join(
        lines
        + ["", "Tags can overlap. Unknown pairs count separately from fixes and regressions.", ""]
    )


def junit(report):
    """One policy test plus one test per affected case and trial, without inventing pass counts."""
    suite = ET.Element("testsuite", name="evalu8." + report["split"])
    aggregate = ET.SubElement(suite, "testcase", classname="evalu8", name="release-policy")
    failures = errors = 0
    groups = defaultdict(list)
    for row in report["checks"]:
        groups[row["case_id"], row["trial"]].append(row)
    per_case = {cause for row in report["checks"] for cause in row["blockers"]}
    general = sorted(set(report["blockers"]) - per_case)
    if general:
        ET.SubElement(aggregate, "failure", message=", ".join(general))
        failures += 1
    for (case, trial), rows in groups.items():
        node = ET.SubElement(suite, "testcase", classname="evalu8." + case, name=f"trial-{trial}")
        details = "\n".join(
            f"{r['check']} {r['baseline']} -> {r['candidate']} ({r['reason']})" for r in rows
        )
        blockers = sorted({cause for r in rows for cause in r["blockers"]})
        if blockers:
            if "incomplete_evidence" in blockers:
                kind = "error"
                errors += 1
            else:
                kind = "failure"
                failures += 1
            ET.SubElement(node, kind, message=", ".join(blockers)).text = details
        else:
            ET.SubElement(node, "system-out").text = details
    suite.attrib.update(tests=str(len(groups) + 1), errors=str(errors), failures=str(failures))
    return ET.tostring(suite, encoding="unicode", xml_declaration=True)


def _label(value):
    return escape(str(value).replace("_", " "))


def _finding(row):
    category = (
        "evidence"
        if "incomplete_evidence" in row["blockers"]
        else (
            "blocked"
            if row["blockers"]
            else ("fixed" if row["candidate"] == "pass" else "existing")
        )
    )
    return (
        f'<tr data-category="{category}"><td><b>{escape(row["case_id"])}</b> · {row["trial"]}</td>'
        f"<td>{escape(row['check'])}</td><td>{row['baseline']} → {row['candidate']}</td>"
        f'<td><span class="{category}">{category}</span></td><td>{escape(row["reason"])}</td></tr>'
    )


def html_report(report):
    impact = report["impact"]
    blocked = report["decision"] == "block"
    state = "block" if blocked else "pass"
    causes = " · ".join(map(_label, report["blockers"])) or "All configured requirements met"
    notes = "".join(f"<li>{escape(note)}</li>" for note in _note(report))
    stats = [
        ("Baseline passed", f"{impact['baseline_passed']}/{impact['attempts']}"),
        ("Candidate passed", f"{impact['candidate_passed']}/{impact['attempts']}"),
        ("Fixed", impact["fixed"]),
        ("Regressed", impact["regressed"]),
        ("Unknown", impact["unknown_attempts"]),
    ]
    cards = "".join(f"<section><small>{k}</small><strong>{v}</strong></section>" for k, v in stats)
    segments = "".join(
        f"<tr><td>{escape(tag)}</td><td>{m['attempts']}</td><td>{m['baseline_passed']}</td><td>{m['candidate_passed']}</td><td>{m['candidate_families_all_passed']}/{m['families']}</td></tr>"
        for tag, m in [("All observations", impact), *report["slices"].items()]
    )
    rows = "".join(_finding(r) for r in sorted(report["checks"], key=lambda r: not r["blockers"]))
    provenance = report["provenance"]
    versions = " · ".join(
        k.title() + " " + escape(str(provenance[k]))
        for k in ("baseline", "candidate", "environment")
        if provenance.get(k)
    )

    def metric(side, k):
        v = report[side][k]
        return "Unavailable" if v is None else f"{v:.6g}"

    costs = "".join(
        f"<tr><td>{label}</td><td>{metric('baseline', k)}</td><td>{metric('candidate', k)}</td></tr>"
        for k, label in [
            ("cost_usd", "Total cost (USD)"),
            ("cost_per_success_usd", "Cost per success (USD)"),
            ("p95_ms", "P95 latency (ms)"),
        ]
    )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Evalu8 · {state} · {escape(report["version"])}</title>
<style>{STYLE}</style>
<main><header><b>evalu8</b><small>{escape(report["version"])} / {report["split"]}</small></header>
<h1 class="{state}">{"Checks blocked" if blocked else "Checks passed"}</h1>
<p>{causes}</p><b>{versions}</b><ul>{notes}</ul><div class="stats">{cards}</div>
<h2>Findings</h2>
<div class="filters"><input type="search" placeholder="Search cases and checks" aria-label="Search findings">
<select aria-label="Filter findings"><option value="">All findings</option><option>blocked</option><option>evidence</option><option>fixed</option><option>existing</option></select>
<output aria-live="polite"></output></div>
<div class="scroll"><table><thead><tr><th>Case · trial</th><th>Check</th><th>Baseline → candidate</th><th>Status</th><th>Observation</th></tr></thead>
<tbody id="findings">{rows}</tbody></table></div>
<p>{"Counts above refer to paired attempts. One attempt can produce multiple findings." if rows else "No differences or nonpassing checks."}</p>
<h2>Coverage by tag</h2><div class="scroll"><table><thead><tr><th>Tag</th><th>Attempts</th><th>Baseline passed</th><th>Candidate passed</th><th>Families passing every candidate attempt</th></tr></thead>
<tbody>{segments}</tbody></table></div><p>Tags may overlap. Unknown pairs count separately from fixes and regressions.</p>
<h2>Cost and latency</h2><table><thead><tr><th>Metric</th><th>Baseline</th><th>Candidate</th></tr></thead><tbody>{costs}</tbody></table>
<footer>Dataset <code>{report["dataset_hash"]}</code><br>Policy <code>{report["policy_hash"]}</code></footer></main>
<script>{SCRIPT}</script></html>"""


STYLE = """*{box-sizing:border-box}body{margin:0;background:#f4f6f8;color:#182b3b;font:15px/1.5 system-ui,sans-serif}
main{max-width:1130px;margin:auto;padding:30px 4vw 64px}header,.filters{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
header{justify-content:space-between;border-bottom:1px solid #cfd9e0;padding-bottom:14px}
header b{font-size:24px;letter-spacing:-1px}small,output,p,footer{color:#486074}
h1{font-size:clamp(2rem,5vw,3.5rem);margin:30px 0 0;line-height:1.1;letter-spacing:-.04em}
h2{margin:36px 0 14px;font-size:20px}.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(128px,1fr));gap:10px;margin-top:24px}
section,input,select,table{background:white;border:1px solid #dee6eb;border-radius:9px}
section{padding:16px}strong{display:block;font-size:28px}input,select{padding:10px;font:inherit;color:inherit}input{max-width:100%}
.scroll{overflow-x:auto;margin-top:10px}table{border-spacing:0;text-align:left;width:100%}th,td{padding:12px 14px;border-bottom:1px solid #e5ebef}
th{font-size:13px;color:#486074}span{font-weight:650}.blocked,.block{color:#a02d20}.fixed,.pass{color:#006755}
.evidence{color:#855000}footer{margin-top:32px;overflow-wrap:anywhere;font-size:13px}ul:empty{display:none}
main{overflow-wrap:anywhere}span{border-radius:4px;padding:3px 7px;background:#e9eff4}
span.blocked{background:#fce3de}span.fixed{background:#dcf5ec}span.evidence{background:#fff1c7}
@media screen and (max-width:650px){
.stats{grid-template-columns:repeat(6,1fr)}section{grid-column:span 2;padding:10px}
section:nth-child(-n+2){grid-column:span 3}strong{font-size:22px}
.scroll table,.scroll tbody{display:block}.scroll thead{display:none}
.scroll tr:not([hidden]){display:grid;grid-template-columns:1fr 1fr;border-bottom:2px solid #ced9de}
.scroll td{display:block;padding:10px;border:0}.scroll td:last-child{grid-column:span 2}
.scroll td:before{display:block;font-size:12px;color:#486074;margin-bottom:4px}
.scroll td:nth-child(1):before{content:'Tag'}.scroll td:nth-child(2):before{content:'Attempts'}
.scroll td:nth-child(3):before{content:'Baseline passed'}.scroll td:nth-child(4):before{content:'Candidate passed'}
.scroll td:nth-child(5):before{content:'Families passing every candidate attempt'}
#findings td:nth-child(1):before{content:'Case · trial'}#findings td:nth-child(2):before{content:'Check'}
#findings td:nth-child(3):before{content:'Baseline → candidate'}#findings td:nth-child(4):before{content:'Status'}
#findings td:nth-child(5):before{content:'Observation'}}
@media print{.filters{display:none}tr[hidden]{display:table-row}.scroll{overflow:visible}main{padding:0}}"""
SCRIPT = """const q=document.querySelector('input'),s=document.querySelector('select'),rows=[...document.querySelectorAll('#findings tr')];
function filter(){let count=0;for(const r of rows){r.hidden=!!((s.value&&r.dataset.category!==s.value)||!r.textContent.toLowerCase().includes(q.value.toLowerCase()));if(!r.hidden)count++}
document.querySelector('output').textContent=count+' of '+rows.length+' findings'}
q.addEventListener('input',filter);s.addEventListener('change',filter);filter();"""


def write_report(report, output):
    output.mkdir(parents=True, exist_ok=False)
    save(output / "release.json", report)
    for name, render in [
        ("summary.md", summary),
        ("junit.xml", junit),
        ("report.html", html_report),
    ]:
        (output / name).write_text(render(report), encoding="utf-8")
