# Catalogue of misreadings

Read this when a net is open, two nets are merged, or a clearance error sits at a label or a part outline. Each row is a
case from the SH-101 synth board: what it looked like in the checks, what it really was, how it was found, and the kind
of fix. Places are named by the nearest label so the case can be looked up in the project log.

| Symptom in the checks | What it was | How it was found | Fix |
|---|---|---|---|
| Island of four pads on +14 V with no supply; a 41 mm wire proposed | Three errors in one chain: a jumper cut short at its letter, two strips joined under the label "TR13", and a cut under the ring of C17 that had been made to settle the net conflict the join created | `ref_compare.py jumpers`: reference +14 V jumper 13 mm, rebuilt ground jumper 5.5 mm sharing one end. Then pixel maps: dashes run on to the bus, paper in every glyph gap, copper on both sides of the ring line | Jumper to full length, cuts along the gap, bridge under the ring. No wire |
| The same area: nine ground pads grounded only through that jumper | A thin track from a ground pad to the main ground had been given +14 V because the model led it through a ring line into the +14 V column; its other end was a "dead end at the jumper dashes" | Reference route of the ground net ran along that track. Perimeter check: the only other ground within 1 mm was at its dead end, with copper between | Cut our crossing, bridge to the pad, bridge under the dash |
| Base of a transistor open; an 11 mm wire proposed, and our own wire for the neighbouring net already lying beside | A tongue of copper from the resistor pad and a channel from the transistor pad both run under the label "TR6"; the model had sewn both to the neighbouring net along the edge of the ink | Reference routes both nets in copper with no jumper. Maps: copper both sides of the lead line at the tongue, paper between tongue and the neighbour's land | Bridges under the label, cuts of our joins. Middle 1.7 mm assumed |
| Clearance error 0.16 mm between two anode nets at the label "D18" | Not a gap: the "leg" belonged to the first net's riser; the build had drawn our arc across paper to join it to the second net | Reference has two nested arcs there. Maps: paper in the gap "1"–"D" and in the channel left of the diode line, copper both sides of the first diode's line | One cut of our arc, one bridge. The rest of the outer arc is under ink and was left to the wire already decided |
| Capacitor pin open at the crystal | The part outline holds three holes, not four; one lead of each of two capacitors shares the middle hole. Our pad stood on paper | Looking at the outline: three holes in a row. The reference redraw has four, so here the reference was *not* the guide | Pads moved to the drawn holes, shared hole with a DRC exclusion |
| Two nets swapped across a jumper: gate output and a port line | Parallel strips keep their order under the jumper's dashes; the join had swapped the two middle ones, and a false hole had been recognised between them | Counting strips on both sides of the dashes; the reference shows the two nets as parallel tracks | Bridges in strip order, cuts, drop of the false hole |
| Ground island of four pads open | A strip from the capacitor's ground pad to the local ground band had been cut by our arc | Follow each pad's copper on both scans; "a net cannot be a 12 mm dead end" | Cut our arc, bridges |
| Signal net (gate input) split in two; a jumper wire considered | The strip runs under the label "C15"; copper patches show in both glyph gaps exactly on the line between the two visible ends. A cut "of a ground tongue" would have removed the strip's own copper | Pixel map after a composite frame had suggested "the label stands on paper" | Bridge under the label |
| Floating piece 0.1 mm from a pad, hole clearance error | Part ink (the edge of an outline line), part unclear; the two scans are different printings there. The pad itself is a predicted one, 0.45 mm off the white spot of the hole | Row profiles left and right of the piece; an independent reader refuted the first guess "edge of the ground land" | Shorten the ink end only; leave the unclear part; record the pad offset |
| Our long wire where the reference has an ordinary 10 mm jumper | Probably a drawn jumper that was not recognised | `ref_compare.py jumpers`: reference jumper with no partner, a rebuilt multi-piece wire near one end | Open: check the dashes and both holes on the scan |

## What the cases have in common

- **The pipeline decided under ink.** It joined across a label because the grey there looked like copper, or cut under an
  outline because two nets collided. Every one of these was a decision the scan did not support.
- **One wrong join makes two symptoms.** A net loses its supply and another gains a strange connection, a few centimetres
  apart. Proposals for two wires in one area are the signature.
- **Earlier "no path" verdicts were verdicts about the model.** "The island has no other way to ground" was true of the
  model, in which the real ground track carried another net. Re-read the scan, not the model, when a verdict blocks you.
- **The reference is a guide, not a proof.** It was right about nets every time and right about routing most times, but its
  crystal block has four holes where the original has three, and one of its arcs runs where the original has paper.
