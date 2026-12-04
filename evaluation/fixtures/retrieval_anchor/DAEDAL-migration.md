# Proposed DAEDAL record update

For a separate review in DAEDAL, add the following field to each of R-031, R-032 and R-034 in the canonical episode bank. If a record already has reviewed retrieval paths, append the path once.

```json
{"retrieval_paths": ["aider/coders/editblock_coder.py"]}
```

Keep each episode’s historical sources and trigger. Rebuild the derived store from the reviewed records. Check the original task with the exact path under response schemas 2 and 3. R-034 should reach governance and require trigger confirmation for admission.
