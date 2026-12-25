# The observation that disappeared before the callback

[CM551 Calibration Lab](../README.md) · [Paired observations](../research/pulse_observations.json) · [Python](../cm551_lab/pulses.py) · [Tests](../tests/test_pulses.py)

The simulator saw a one-tick interruption. By the next callback, the input was back to normal. In five of six placements the original observer still allowed the simulated extra command. A log of just the callbacks would have made those five results look ordinary.

## Replay the comparison

```sh
python -m cm551_lab --pulses
python -m cm551_lab --pulses --json
python -m unittest discover -s tests -p test_pulses.py
```

Each column below starts from the same saved simulation state. The event was injected at a different offset in each run. For each offset and version, one trial contained a pulse and one was a matched control. Each callback came one tick after the selected offset.

| Relative tick | 0 | 2 | 4 | 6 | 8 | 10 |
|---|---|---|---|---|---|---|
| Input observed, both versions | Yes | Yes | Yes | Yes | Yes | Yes |
| Extra command remained, original | Yes | No | Yes | Yes | Yes | Yes |
| Extra command remained, revised | No | No | No | No | No | No |
| Extra command remained, no pulse, both versions | Yes | Yes | Yes | Yes | Yes | Yes |

The fourth row rules out an easy mistake. A change that disabled the extra command in every trial would also have passed all six pulse cases.

The revised observer checked the input at selection and held a flag until the next callback. Both changes were present in the comparison. These runs cannot isolate the effect of either change on its own.

## A smaller, independent test

The following example models four observations followed by a callback. `1` means the condition was present, `0` means absent and `?` means no sample was taken.

| Input history | Last observed value | Flag held until callback |
|---|---|---|
| `0 1 0 0` | Absent | Present |
| `0 ? 0 0` | Absent | Absent |
| `0 0 0 1` | Present | Present |

The middle row is indistinguishable from an uneventful interval at the callback. Saving a flag cannot recover an input that was never sampled.

The [exhaustive test](../cm551_lab/pulses.py) tries all 256 eight-bit sequences in two consecutive windows of four samples each. Of 512 windows, 480 contain a pulse. The latest value alone misses 224. A flag that clears at each callback misses zero and gives zero false positives. The second window catches a flag that fails to reset.

## Where the evidence stops

The [data file](../research/pulse_observations.json) records relative offsets and Boolean observations from two versions of an offline SW4 experiment. `observed` means the local condition was seen. `latched` means the event flag was nonzero. `extra_at_callback` means either modeled addition remained at the next callback. Each row records the same trial in both versions.

The public check recounts those observations and runs the small independent model. It does not run the private firmware experiment. The six placements are specific tests of an observer, with no estimate of an on-road failure rate. The [206 ms drive study](../replay/METHOD.md) is a separate experiment.
