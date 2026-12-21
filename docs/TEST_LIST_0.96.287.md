# Test list for 0.96.287 (a full evening of checks)

Say each one in your normal voice. Tick off what works. If something fails, note the exact words you said and the time; the log and the diagnostics zip have the rest.

## A. Red alert (you will use it a lot tonight)
1. "Red alert." (she turns it on)
2. "Turn off red alert." (this used to be able to turn it ON by mistake; it must turn it OFF now)
3. "Red alert." then "Stand down."
4. "Red alert." then "Cancel red alert."
5. Say "turn off right alert" fast and a bit mumbled (the repair table should treat it as red alert off).
6. "Battle stations." then "Red alert off."

## B. Sub targeting (the experiment). Target a SCANNED ship first (scan level 3)
7. "Sub target the power plant." Start from NO part selected. Note how long it takes (the old way took 7 to 13 seconds).
8. Do it 5 more times on different ships, each from "no part selected".
9. "Sub target the engines."
10. "Sub target the shield generator."
11. "Sub target the weapons." then "Next weapon" twice.
12. Red alert on, then let her auto target the power plant by herself a few times.
13. Afterwards open the log and search for "Sub target experiment". Send me the zip: it holds subtarget_experiment.jsonl.

## C. Screen waits (new, follows Status.json)
14. Open a full screen (galaxy map), then say "open the navigation panel". It should back out and open the panel without a long pause.
15. Same from the system map.
16. Say "open the contacts panel" a few times. It must never close a panel it just opened.

## D. Quick command sweep
17. "Request docking."  18. "Lower the landing gear." then "Raise the landing gear."  19. "Deploy hardpoints." then "Retract hardpoints."
20. "Cargo scoop."  21. "Night vision on."  22. "Next target."  23. "Target highest threat."  24. "Open the galaxy map."

## E. The newer things (stages 2 to 5)
25. "How notorious is my ship?" after a crime, then after paying a fine.
26. "Is my ship clean?"
27. "Where did I park my Python?" (open the shipyard ship list first, once)
28. "Where is my frame shift drive?" (open module storage first, once)
29. "How much tritium is on my carrier?" and "How much money is in my carrier?"
30. "Any community goals?"
31. "Request stocking." (a deliberate mishearing: it should become request docking)
32. Say "Starling" then pause a second, then "I need this" (the wait after her name).

## F. Dashboard (new pages)
33. Open What she reacts to (under Her). Does it open quickly?
34. Set Docked to Quiet, dock: no line from her. Set it back to She speaks.
35. Settings set menu: choose Quiet, Save; then choose Undo the last preset.

## G. End of the night
36. Press the diagnostics button and send me the zip. Tell me anything that felt slow or odd, with the time.
