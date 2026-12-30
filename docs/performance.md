# Measured limits

What one host did with one build. These are measurements, not guarantees, and nothing here compares the engine with another product.

## Where they were measured

Blood 0.0.25 release build of 6.1 MiB, in an Ubuntu 24.04 virtual machine with 2 virtual CPUs (x86-64, family 6 model 78), 3.9 GiB of memory and ext4 on a virtual disk. The macOS host has 2 physical cores and ran other work. A durable write to the disk took 2 to 5 ms in the median and up to 19 ms at the 95th percentile.

Every time below depends on that write latency: a one-step run makes 11 durable writes. Measure on the target disk before relying on a number.

## One command and an idle scheduler

Two measurements of each.

| Measure | Result |
| --- | --- |
| Start of the executable | 1.7 and 2.3 ms median |
| `run` of one local step | 41 ms median, 59 and 82 ms at the 95th percentile |
| Each further step | 13 and 16 ms |
| State added by an 11-step run | 13 KB |
| Scheduler memory with 10, 100, 1,000 definitions | 8.2, 8.7, 13.8 MiB resident |
| Scheduler CPU while nothing is due | under 0.4% of one CPU |
| Loading 1,000 definitions for the first time | 4.3 and 6.9 s |
| Due instant to first step running | 307 and 367 ms median, 558 and 543 ms at the 95th percentile |
| Restart to triggers evaluated, 100 definitions | 371 and 575 ms median |

## Under a memory limit

Every workflow was due every 60 seconds with one local step, for two or three instants. The scheduler and its worker ran on one CPU under a cgroup limit with swap disabled, with the default of one worker.

| Definitions | Limit | Scheduler peak | Whole group peak | Started | Skipped, still running | Completed per second |
| --- | --- | --- | --- | --- | --- | --- |
| 10 | 256 MiB | 9.4 MiB | 7.6 MiB | 20 | 0 | all |
| 100 | 256 MiB | 10.6 MiB | 10.4 MiB | 200 | 0 | all |
| 1,000 | 256 MiB | 22.8 MiB | 26.9 MiB | 1,409 | 591 | 7.1 |
| 10 | 512 MiB | 9.4 MiB | 7.6 MiB | 20 | 0 | all |
| 100 | 512 MiB | 10.6 MiB | 10.3 MiB | 200 | 0 | all |
| 1,000 | 512 MiB | 23.3 MiB | 27.5 MiB | 1,480 | 520 | 7.2 |

No run was started twice, nothing was killed for memory and no process was left behind. The scheduler peak is its own resident high-water mark; the group figure is what the kernel charged to the limit for every process together, and the two count shared file pages differently.

**1,000 workflows a minute is more than one worker finishes.** It needs 16.7 runs a second and about 7 were completed. An instant whose previous run is unfinished is recorded as `skipped_overlap`; runs still waiting stay in the state and are finished later. On a host like this, plan for fewer than 400 one-step runs a minute, and fewer on a slower disk or with real external programs. More than one worker was not measured.

## Around a Blood ETL delivery

The same job of 10,000 rows, ten times each way. Both deliver the same five files byte for byte.

| Command | Median time | Peak memory of one process |
| --- | --- | --- |
| Blood ETL alone | 251 ms | 11.0 MiB |
| The same delivery as a workflow step | 354 ms | 11.1 MiB |
| A workflow with one local step | 45 ms | 8.8 MiB |

The workflow adds about 100 ms and 9.4 KB of state to a delivery.

These times were measured before a later change to how a tool's output is read. Six alternating runs of the builds before and after it, on a busier host, took a median of 1.44 and 1.48 times the engine's own duration; single runs ranged from 1.19 to 1.97, so a difference of that size cannot be told apart there. The one-step and load figures above start no external program.

## Repeat the measurements

```sh
python3 benchmarks/resource_probe.py ./blood-automate
python3 benchmarks/resource_probe.py ./blood-automate --limit 256
python3 experiments/delivery_overhead/run_probe.py ./blood-automate /path/to/blood-etl
```

The second needs passwordless `sudo` and systemd. Raw results are in [experiments/resources](../experiments/resources/results.json) and [experiments/delivery_overhead](../experiments/delivery_overhead/results.json). Recovery under repeated kills is covered by [the soak test](../experiments/recovery_soak/README.md).
