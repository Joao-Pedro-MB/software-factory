# Lessons log

One entry per decision about a candidate lesson, newest last. The log is append-only: `factory lessons record` adds entries
and never rewrites one, and you may edit the file by hand (fix a note, add context above the first entry), but a line that
starts with `## ` must be an entry in this shape, because `factory lessons record` and the tests read them back:

    ## YYYY-MM-DD <lesson id>
    - lesson: what the retro observed (one line)
    - evidence: what in the run showed it (one line)
    - target: prompt `implement`
    - bench: sweep <id>, <variant> a/b (rate; 95% Wilson interval) against base c/d (...); whether the intervals overlap
    - decision: accepted, rejected or deferred
    - note: your reason (one line)

A lesson is accepted only after a bench sweep in which a variant holding the patched copy is not worse than `base`
(`factory bench report` says plainly when the two cannot be told apart; that is not the same as "no worse"). Entries start
below this line.
