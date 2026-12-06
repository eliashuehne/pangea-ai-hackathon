# Valencia judging entry implementation plan

**Goal** Make the judged Valencia twin, its local fallback, and its evidence easy to find.

**Architecture** The README links to the existing hosted and local routes. The API continues to serve both sources through its existing interface.

**Spec** The official brief linked from the README requires a flyable twin, worst-case controls, and replayable receipts.

- [x] Check the Valencia deep link through the public ingress and identify the controls in the hosted viewer.
- [x] Replace obsolete status text and point to the network model, the submitted satellite finds, and the jury replay command.
- [x] Add a local fixture-mode command and deep link. Work on the film remains in PR #170.
- [x] Run the register and plan checks, the backend suite, and the web build. Check the README diff before requesting review.
