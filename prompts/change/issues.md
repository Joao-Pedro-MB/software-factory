## This run changes an existing project

There is no scaffold: the code is the project's own, and `docs/PRD.md` specifies
one change to it. Use as few work items as the change needs. A small change is
ONE item; split only where a part can be built, tested and kept on its own
(for example the behaviour first, then an option that builds on it). Never make
an item for a layer, for "write the tests" or for "update the docs": tests,
and whatever the project requires a change to carry (a changelog entry,
documentation), belong to the item that makes the behaviour.

In each item:

- `Interfaces` names the existing functions, types, commands or endpoints the
  slice changes or builds on, with their signatures as they are in the code now
  (`path:line`), and what they become.
- `Constraints` also holds the rules of `.factory/project.md` that bind the
  slice, copied word for word.
- `Notes` names the files to touch, the existing code to imitate and the
  existing test file the new cases go next to.
