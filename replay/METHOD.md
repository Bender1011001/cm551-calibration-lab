# How to challenge the result

[Overview](README.md) · [Interactive study](https://bender1011001.github.io/cm551-calibration-lab/) · [Tests](test_replay.py)

For an experiment using your own binary, see the [desktop runner](FIRMWARE.md). This page describes the separate investigation using saved observations and controlled replays.

## The question

The first drive contains a 206 ms interval with 28 messages to a VP44 injection pump. The fuel field is 4,087 throughout. The CSV download presents the recorded values and two separate simulation setups side by side. The packet column starts at one. The timing field goes from 2,637 to 2,037. On the command scale, 600 counts × 3/256° per count gives 7.03125°. Measuring actual injection would require another observation.

The truck was reported to have an SW4 calibration. The replay uses a saved SW4 image. The CAN recording cannot identify the exact installed binary. The factory J90268.04 image appears separately in the startup comparison. The two images must stay separate when drawing conclusions about behavior.

## 1. Test the explanation

The working hypothesis was that a downstream limit hides a rising demand. The controller uses internal load to select a timing correction even when the fuel word cannot rise further. A simple increasing pedal input is a possible cause. Dash samples are too sparse to recover that input from the road event.

The replay uses the last pump speed as a proxy for future crank events, with an empirical adjustment for six cycling tags. Every third modeled capture publishes a period. The firmware uses the last four published periods for the speed calculation. In the main case the simulation held operating mode steady, selected increasing load and used a declining correction from table 8017.

| Compared pair | First value | Last value | Decrease |
|---|---:|---:|---:|
| Recorded timing | 2,637 | 2,037 | 600 |
| Main simulated timing | 2,637 | 2,055 | 582 |
| Constant-speed control with normal lookup | 2,637 | 2,052 | 585 |
| Same constant-speed case with correction held | 2,637 | 2,637 | 0 |

Only the final two rows form a controlled intervention. They use identical input histories and the earlier constant-speed schedule. The host holds the lookup result at its initial value in one run. The intervention leaves the fuel selection and other outgoing fields unchanged. Using the constant-speed control as the comparison prevents attributing a speed or scheduling change to the table.

For this bounded path, the base term stayed at 331. To recover the outgoing timing word, add the supplied correction and round the positive total down to a multiple of three. At the end of the primary replay, 331 + 1,725 = 2,056, which the controller packs as 2,055. [review.py](review.py) checks each sample and recomputes the errors. It cannot derive the correction independently without the private calibration.

The higher-fidelity speed input improved mean absolute speed error from 8.96 to 6.13 RPM against the constant-rate case on the new schedule. It also worsened mean timing error from 0.172° to 0.266°. This was a useful negative result. A closer match on one channel does not identify the true input history.

## 2. Predict timing windows from a different drive

The estimator looks for a recurring instant when a new command can become visible. A new calculation may leave the value unchanged. A predicted hold is falsified if the recorded value changes within a window where an update should be impossible.

1. Use changed intervals up to 19 ms in the first drive between seconds 200 and 410. Each interval brackets an update. For each candidate frequency, map its midpoint to a point on the unit circle. Their vector sum is largest when the phases concentrate. Search 48–52 Hz, then refine the peak. The result is 50.131351 Hz, or 19.9475973 adapter ms.
2. Freeze the period. For the event, use the last 512 eligible changes strictly before its first packet to set phase. Relative times alone assign 27 of 28 packets to the observed step index. Packet 7 is the miss. Comparing levels assumes successive distinct values correspond to successive updates.
3. On the return drive, maintain a rolling window of 512 earlier changes. For each eligible interval, predict first, score the observed change second and only then update phase. Throw the history away at a group break. This permits phase adaptation without using the answer to predict itself.
4. Compare a nominal 19.968 ms period on the same adapter timestamps. Expand possible update windows at both ends by each stated margin. Intervals near the boundary become unscored. The browser recomputes this comparison as the slider moves.

| Margin | Measured period, wrong / predicted holds | Nominal control, wrong / predicted holds |
|---|---:|---:|
| 0 ms | 215 / 10,547 | 3,072 / 10,586 |
| 0.5 ms | 14 / 9,095 | 2,596 / 9,092 |
| 1 ms | 0 / 7,605 | 2,145 / 7,646 |

There are 29,135 eligible return intervals. At a 1 ms margin the measured-period model makes a hold claim for 26.1% of them. The remaining intervals provide no hold verdict. These numbers measure consistency of update opportunities. The return drive never repeated the maximum fuel condition. Long-run time comparisons with the recorder clock put the measured period around 19.9685 host ms. The nominal-period comparison illustrates a clock-domain mismatch and cannot measure the physical oscillator.

## 3. Compare the processor engines

The private experiment used the same application bytes and modeled inputs in two execution engines. Unicorn ran as a 68020 with host support for the short interrupt return frame. A bare CPU32 implemented the exception and return internally. The first ordinary application waits matched on both firmware images. For SW4, 2,091 register and writable-memory comparisons cover the initial handoff, 894 foreground segments and 1,196 interrupt returns. The returns comprise 650 captures, 447 periodic calls and 99 message callbacks. A common peripheral model can be wrong in both runs.

The private CPU32 experiment inserted the message interrupt at 871 positions for packet 7 and 1,317 for packet 10. In both calls the word changed after instruction 591. Requests with 136–143 completed instructions were deferred to 144. This outcome demonstrates a timing mechanism. The road recording lacks instruction-level timestamps.

[cores.py](cores.py) applies this testing method to a new, six-instruction writer and a two-instruction reader. The example deliberately uses different values, memory and code from the controller. CPU32 decides when to enter the reader. On the Unicorn side the host checks the interrupt mask and supplies a short exception frame, executes the reader and restores state at the return instruction. Each position checks the normalized code path, selected registers, full mapped bytes, admission point and published value. The stored [sample run](data/synthetic.json) provides an inspection option without the optional dependencies.

## 4. Find a result that rules something out

A deliberately simple missing-tooth model passes a double interval into the period calculation once every 35 visits. The longest continuous return idle window was selected by pump speed, independent of the speed command being scored. Across 4,200 tested alignments, the model predicted 363–389 samples below 770 RPM out of 1,127. The command stream contained zero. These are sample counts, not separate dips. This rejects that input history for the selected window. Alternative routing or earlier compensation remains possible. This experiment is summarized from the private study.

## Data dictionary

[trace.json](data/trace.json) contains only selected integer fields. All times are relative to the event.

| Field | Origin and meaning |
|---|---|
| ms, recorded, fuel | Elapsed adapter milliseconds, observed timing and fuel command counts |
| simulated, load, correction | Main replay timing, internal selected load for timing and table output |
| load_age | Difference in scheduler ticks between the latest fuel choice and the choice used by timing |
| active, held | Separate constant-speed control timing before and after holding the correction |
| test_load, test_converted | Control lookup load and uncapped fuel conversion |
| test_correction, held_correction | Natural and substituted corrections in the control pair |
| arrivals, summary | Reduced interrupt boundaries and aggregate results from the private runs |

[cadence.json](data/cadence.json) preserves only the inputs required by [cadence.py](cadence.py).

* training_half_ms contains 4,477 eligible midpoints in half milliseconds relative to the start of the training block.
* prior_half_ms contains the 512 pre-event midpoints in half milliseconds relative to packet one.
* return_intervals uses a signed integer format. A negative value means timing changed in an eligible interval. Positive values through 19 mean unchanged. The magnitude is elapsed adapter milliseconds. Larger positive values only advance time. Contiguous long excluded intervals may be combined. Zero marks a break and clears the phase history.

Timing intervals may indirectly reflect engine speed. All data are limited to this investigation. Absolute times, raw frames, identifiers, firmware and calibration files are excluded.
