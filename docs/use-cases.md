# Use cases

Notes from a web search on 2026-11-28. The sources are engineering blogs, vendor help pages and papers, not a user study. The claim that small hardware teams are the main audience is an inference: no source speaks to team size or tooling budgets.

## Who needs this

A mechanical design engineer or tolerance analyst who has to show that a moving mechanism keeps a required gap while manufactured parts vary. Nominal CAD checks answer "does it clear on paper". This tool answers "does it clear at the worst allowed placement, and where exactly does it stop clearing".

## What the sources say, and what the tool does or will do about it

| Finding | Source | Tool response |
|---|---|---|
| Interference checks assume a nominal assembly. Engineers ask whether clearances hold against tolerances. | [PTC Community thread](https://community.ptc.com/t5/PTC-Community-Networking/Interference-Checking-Over-a-Range-of-Motion/m-p/450513) | Measure the gap at declared offsets across the motion range, not at nominal only |
| Small part variation can change the motion, change contact order and cause jamming. | [Joskowicz, qualitative and quantitative design](https://www.qrg.northwestern.edu/papers/Files/qr-workshops/QR97/Joskowicz_1997_Qualitative_Quantitative_Design.pdf) | Sweep the motion range with bounded offsets and report the smallest measured gap with its witness points |
| A coarse sample of poses can miss the failure. | B0 fixture: the 0, 30, 60, 90 degree grid sees 8.05 mm at the adverse offset; 45 degrees sees 0.8 mm | Every sweep states that it covers its grid only, and the search issue adds bounded adaptive sampling |
| Worst case over-designs and demands tight tolerances. Monte Carlo can put the out-of-spec rate near 1 percent where worst case fails outright. | [PatSnap](https://www.patsnap.com/resources/blog/rd-blog/tolerance-stack-up-analysis-methods-patsnap-eureka/), [open-source stack-up tool](https://github.com/vincimech010233/tolerance-stackup-capability) | Planned: a sampled yield estimate next to the worst-case result |
| Monte Carlo depends on assumed distributions, and mixing worst-case and statistical inputs without saying so yields neither a bound nor an estimate. | same sources | Planned: the yield estimate labels its distributions as assumptions and never replaces the worst-case result |
| Teams omit contributors such as coatings or gasket compression. | same sources | Offsets are declared bindings, so any extra contributor is one more bounded parameter |
| Reviewers need a record they can re-run. | spec sections 5.3 and 6.3 | Planned: evidence bundle and offline replay, plus a one-page report (the CLI prints re-runnable numbers today) |

## Not covered

- Real CAD import (STEP plus a sidecar file for joints and tolerances). Deferred; the synthetic fixture comes first.
- Datum strategy, form tolerances, metrology, fastener engagement, thermal paths. The tool measures one declared pair under declared offsets and says nothing else.
- Certification. No result is a safety statement about an assembly.
