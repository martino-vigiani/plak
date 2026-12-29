# bench: how well does Claude work inside Plak?

Real requests, sent to a real Claude in a Plak of its own, on songs written note by note so the right answer is always known. What counts is measured on the project and on the sound, not on what the answer says about itself.

```sh
export PYTHONPATH=$PWD                      # from the root of the repository
P=server/.venv/bin/python
$P -m bench.run ~/plak-bench/before         # ~20 s and ~$0.10 (list price) each, on your Claude plan
$P -m bench.score ~/plak-bench/before --judge
# change something, then
$P -m bench.run ~/plak-bench/after
$P -m bench.score ~/plak-bench/before ~/plak-bench/after --judge
```

Six kinds of points: what was asked is there (`did`), the rest is as it was (`kept`), the answer is true (`true`), it holds up as music (`music`), the reply is usable (`answer`), time and steps (`thrift`). A case is passed when every `did` and `kept` is met.

Cases marked `held` are not for tuning: look at them only to compare the finished work. How to write a case: `kit.py`. A case that passes with `--null` (Claude did nothing) proves nothing.
Nothing is played, and your own projects are never touched.
