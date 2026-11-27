# Briefs, records, question sheets and acceptance

Read this before delegating an area to an agent or putting a question to the user.

## Brief for a read-only analysis agent

Keep it to one page and point at files instead of retelling them. The agent reads; it does not edit data, run KiCad or
commit. Sections that worked:

1. **State.** The build it reads (board document, islands, netlist), and the tools: pixel map, gate, frame scripts.
2. **Two readings.** M — what the model has now, with element ids and coordinates. N — the candidate, as a chain of links.
3. **What is already known — "check it yourself, do not take it on trust".** The reference route in rebuilt-board
   coordinates, the orchestrator's maps and frames, the user's remarks verbatim. Mark every guess as a guess.
4. **What to decide.** One numbered item per place, each answered from the pixel maps of both scans as *confirmed*,
   *refuted* or *cannot be decided*, plus one item: "what on the scans speaks against N".
5. **If N holds — prepare, do not apply.** Records, forecast (nets closed, conflicts, new clearances under the rule),
   squares of the new path, and the question sheet.
6. **Hand-over.** A status file, records, images, tools, maps; a report with the table of links and an errors line; an
   answer of at most 15 lines whose first line is a fixed sentence ("reading N: confirmed / partly / refuted; …").
   Say how the report is to be saved. Some harnesses refuse to let a sub-agent create a `.md` file: then the agent
   returns the full text in its answer and the orchestrator saves it verbatim, marked as saved by the orchestrator.

Add a what-if check whenever a reading takes a connection away: "drop the conductor with `what_if.py` and list the pads
that fall off; then walk the outline of that piece and list every other copper within 1 mm; the new source must be named
and shown by a map". Add a compatibility check whenever
the area was edited recently: "recount the strips under this jumper with the last build's bridges in place".

Use the strongest reader for copper on images, and a separate, cheaper agent to apply an approved package. Give the
applying agent stop conditions: an id that no longer resolves, a cut that touches a foreign element, a pipeline stage that
shifts ids or nets elsewhere.

## Record kinds

| Kind | Meaning | Needs the user's answer |
|---|---|---|
| bridge under ink | Join two visible pieces of one strip across a label, a line or a dash | No, if copper shows on both sides and no foreign strip lies within the clearance |
| cut of our join | Remove copper the pipeline added across paper or across a gap between strips | No, if it removes no copper visible on the scan |
| cut, narrow or drop of visible copper | Remove or shrink copper the scan shows, usually for clearance | Yes |
| jumper restored | A drawn jumper read to its full length or given its real ends | Show it; it is a restoration, not a new wire |
| new wire | A conductor the drawing does not have | Yes, and only after the other kinds are ruled out |
| pad moved or resized | A pad that does not stand on the drawn hole | Yes |

For each cut report what it removes by scan class (copper on both scans, copper on one, ink, paper) and by place: copper of
the path itself wrongly given to another net is not the same as a neighbour's real copper.

## Question sheet

One image the user can judge without reading the report:

- Title: the net and the question in one line. Three or four lines of what is the case now and what the scans show.
- An overview row, then one row per place: **scan (grey) | second scan | now | after + proposal**, same field in all four,
  a scale bar, nets coloured the same way on every row, bridges and cuts in two fixed colours, labels in the user's language.
- Under each row, the numbers that decide it, including what cannot be seen.
- At the bottom the options, the recommended one first, each with its cost: copper removed, what stays assumed, what
  remains open. Always include "leave it" or "wait for a better source" when the evidence is weak.

Then ask with two to four options. Put the weak points into the question itself, not only on the sheet. After the answer,
show a before / after frame of the built board.

## Acceptance of an applied package

Do these yourself, from the files, before telling anyone it is done:

1. Build result: errors, unconnected, parity, exclusions, conflicts, net check; the input hashes differ from the previous
   build only where expected.
2. Geometry diff against the previous build: every changed item lies inside the edited windows.
3. Islands: the nets named in the brief sit on one island each; no island carries two nets.
4. Tests: read the tail of the log, not the agent's sentence.
5. `ref_compare.py nets` and `spice_two_sources.py` on the new build; the same run on the previous build showed the difference.
6. DRC with every error listed, when the count of errors is part of the claim.
7. The log entry: what was applied, the decision it rests on, the numbers, what was not re-checked, and one line of errors
   per agent (model, effort, findings by severity, rounds, whether the first run passed, mistakes of the brief counted
   separately).
