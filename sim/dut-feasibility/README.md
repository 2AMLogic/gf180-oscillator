# DUT feasibility evidence

Append-only output of `python3 -m harness.dut analyze`
([flow](../README.md#dut-feasibility-benches-harnessdutpy)).
`records/<record-id>.md` is a finished record. `corners/<record-id>/` is its
bundle: the KLT request, the execution report, the unit manifest, the executed
decks and the per-point evidence. A finished record and its bundle are never
edited. [`design/README.md`](../../design/README.md) describes each candidate
and links the records it relies on.

## Corrections

A correction to the text of a finished record is added here, newest last. The
record stays as published.

### 2026-12-22: replay backend of eight v3 records

Eight records of 2026-12-22 publish a replay command that does not run their
request as recorded. Each states `Backend: batch`, and its archived
`request.json` has `backend: batch` with `batch.image_profile: simlong`. The
command in its Environment section passes `--backend local-parallel`.
`klt sim` resolves that flag ahead of the request's `backend` field and reads
the `batch` block only on the batch backend. The published command therefore
overrides the recorded batch backend: it runs every deck of the request on a
worker pool on the host that issues it, without the image profile.

| Record | Decks in the request |
|---|---:|
| [`20261222-164810-40c66dc`](records/20261222-164810-40c66dc.md) | 2 |
| [`20261222-165610-e70d778`](records/20261222-165610-e70d778.md) | 2 |
| [`20261222-170329-0f2a656`](records/20261222-170329-0f2a656.md) | 2 |
| [`20261222-171442-801ca2b`](records/20261222-171442-801ca2b.md) | 2 |
| [`20261222-171525-5f81036`](records/20261222-171525-5f81036.md) | 2 |
| [`20261222-172041-6ddc170`](records/20261222-172041-6ddc170.md) | 50 |
| [`20261222-173309-759d4e2`](records/20261222-173309-759d4e2.md) | 50 |
| [`20261222-173835-ba0621e`](records/20261222-173835-ba0621e.md) | 3 |

The measured values are not affected. Each archived `klt-report.json` shows
the run itself on `batch` with the `simlong` profile and a 600 s capacity
wait given by flag. Only the replay instruction is wrong.

To reproduce the recorded settings, run from `sim/` with the record's id and
a fresh scratch path:

```sh
bundle=dut-feasibility/corners/<record-id>
out=<scratch-path>
klt sim "$bundle/request.json" --backend batch --wait-for-capacity 600 -o "$out" --report-out "$out.json"
python3 -m harness.dut analyze "$out" --decks "$bundle" --report "$out.json"
```

`--backend batch` restates the request's own field. The deck list and the
image profile come from the request. `--wait-for-capacity 600` waits out a
fleet capacity refusal and does not change what runs. Appending `--dry-run`
to the `klt sim` line prints the resolved backend and the planned units
without running anything. With klt 0.10.11.dev396, the client version in the
archived reports, it plans the 50 decks of `20261222-172041-6ddc170` on
`batch` for this command and on `local-parallel` for the published one.

Passing `--backend local-parallel` instead is a departure from the recorded
backend. It needs `PDK_ROOT` set to the pinned installation, every deck of
the request runs on the host that issues the command, and `analyze` records
`local-parallel` as the backend.

The record generator printed `--backend local-parallel` whatever backend the
run used. It now prints the recorded backend (`replay_lines` in
`harness/dut.py`). `sim/tests/test_dut.py` compares the command of every
finished record with the backend the record states and with the table above.
The nine records of 2026-12-21 ran on `local-parallel`, so their command
matches their request. The three of 2026-12-20 have no archived request and
print a generic command.
