---
title: 'How Kubernetes HPA Decides Your Replica Count'
description: 'A deep dive into the four-stage pipeline the Horizontal Pod Autoscaler runs every 15 seconds: formula, stabilization, rate limiting, and clamping.'
pubDate: 'Mar 04 2026'
heroImage: '../../../../assets/2026/03/how-hpa-decides-replica-count-hero.jpg'
tags: ['Kubernetes', 'Infrastructure']
draft: true
---

Most people picture the Horizontal Pod Autoscaler (HPA) as one rule: if CPU goes above the target, add pods. That rule exists, but it is only the first of four stages. The other three are why the HPA can scale later, slower, or less than you expected.

The HPA runs all four stages once per **sync period**, every 15 seconds by default. We'll call one such run a **tick**.

![HPA 4-stage pipeline overview](../../../../assets/2026/03/hpa-pipeline-overview.svg)

The formula proposes a replica count, stabilization smooths it over time, rate limiting paces the change, and clamping keeps the result within bounds. We'll take them one at a time, and then see [how to tell](#finding-the-stage-in-your-cluster) which of them is holding your own pods back.

---

## Stage 1: The Formula

The HPA watches a metric you choose, such as CPU utilization or requests per second, and you give it a **target**: the value that metric should stay at.

**Example:** You want each pod to run at about half of the CPU it requested, so you set the target to 50% utilization.

Every tick, the HPA reads the current value of the metric, divides it by the target to get the **ratio**, and multiplies the current replica count by that ratio:

```
desiredReplicas = ceil(currentReplicas × currentValue / targetValue)
```

**With numbers:** You have 7 pods, the target is 50%, and the average CPU utilization is 70%.

```
ratio = 70 / 50 = 1.4  (40% over target)
desired = ceil(7 × 1.4) = ceil(9.8) = 10 pods
```

The metric is 40% over target, so the formula asks for 40% more pods: 9.8, rounded up to 10. Put differently: together the seven pods use 7 × 70% = 490% of one pod's CPU request, and at 50% per pod that load takes 9.8 pods.

It works the same way going down. If utilization drops to 35%, the ratio is 0.7 and the result is `ceil(7 × 0.7) = ceil(4.9) = 5` pods.

The result, `desiredReplicas`, is only a **recommendation**. The other three stages decide what becomes of it.

We'll follow these seven pods through all four stages. The HPA in this example has one setting for each of them:

- **target** (Stage 1): 50% CPU utilization
- **scale-down stabilization window** (Stage 2): 180 seconds (the default is 300)
- **scale-up limit** (Stage 3): +1 pod per 60 seconds (the default is +4 pods or +100% per 15 seconds, whichever is more)
- **bounds** (Stage 4): at least 1, at most 10 replicas

The scale-up limit is this strict only so that you can watch Stage 3 at work. With the default limit, our seven pods would jump to 10 at once.

The YAML for exactly this setup is in [Configuring the Behavior API](#configuring-the-behavior-api), along with what changes [without a `behavior` block](#without-a-behavior-block).

![Formula ratio and tolerance band diagram](../../../../assets/2026/03/hpa-formula-ratio.svg)

### The ±10% Tolerance Band

The HPA doesn't react to every small wobble of the metric. If the ratio is between 0.9 and 1.1, within **±10%** of the target, Stage 1 returns the current replica count unchanged and nothing scales.

Without the band, the rounding alone would add pods: at 9 pods and a ratio of 1.08, the formula gives `ceil(9 × 1.08) = 10`. With the band, the result is 9.

The 10% is the cluster-wide default. Since Kubernetes 1.35 you can also set a `tolerance` per HPA and per direction.

### Multiple Metrics

If you configure several metrics, say CPU and memory, the HPA computes a recommendation for each one on its own and takes the **maximum**. That way there are enough pods for the most demanding metric.

If one of the metrics can't be read, the HPA still scales up on the ones that work, but it refuses to scale down: the missing metric might have asked for more.

### The Feedback Loop

The formula takes the current replica count as input, and its result changes that count. This is a feedback loop: if the HPA scaled to 8 on the last tick, the formula starts from 8 on this one. The loop is what makes scaling settle. More pods spread the same load thinner, the ratio falls, and once it is inside the tolerance band the formula stops asking for more. You'll see it happen in the trace below.

One simplification until then: we treat every pod as up and reporting its metrics. Pods that are still starting or have no metrics are counted differently, and [Which Pods Count](#which-pods-count) shows how.

---

## Stage 2: Stabilization

The recommendation from Stage 1 can be noisy. One tick says 20 pods, the next says 5, the one after that 18. If the HPA followed each of them immediately, replicas would bounce up and down all the time. This is called **flapping**.

### Look Back Before Acting

Stabilization keeps a **sliding window** of recent recommendations. It stores them raw, as Stage 1 produced them, because it has to see the noise to filter it out. Before acting, it looks back over the window and picks a conservative value.

There are **two separate windows**, one for each direction. Each one decides how far the HPA may move from the current replica count:

- **Scaling up** (window default: 0 seconds, so only the current recommendation): if the current count is below the window's **minimum**, it goes up to that minimum and no further. "Only add what every recent recommendation agrees on."
- **Scaling down** (window default: 300 seconds): if the current count is above the window's **maximum**, it comes down to that maximum and no further. "Someone recently said we need this many pods. Don't rush to remove them."
- **Otherwise**, the count stays where it is.

The current recommendation counts in both windows and is stored in the history afterwards. Taken together, the two windows form a corridor around the current count:

```
upLimit    = min(recommendations in the scale-up window)
downLimit  = max(recommendations in the scale-down window)
stabilized = currentReplicas, raised to upLimit if below it,
             lowered to downLimit if above it
```

`upLimit` is how far up the count may go, and `downLimit` is how far down.

Why the *minimum* for scaling up? Say you set a 60-second scale-up window and a single 15-second spike asks for 20 pods. The older, lower recommendations in the window keep the minimum down, so the HPA only scales up once the high load has lasted the whole window. The scale-down window works the same way in the other direction.

For our seven pods, Stage 2 changes nothing yet: the scale-up window is 0 seconds, so the 10 from Stage 1 passes straight through. The scale-down window gets its turn [after the trace](#and-on-the-way-down), where you'll see it hold our pods.

### What Stabilization Does Not Do

- It does **not** change what Stage 1 computes: the window stores the raw recommendation, never the stabilized one.
- Its result does **not** feed back into the next tick's formula, which always starts from the *actual* replica count.
- It is **not** the last word: the stabilized value still goes through rate limiting and clamping.

---

## Stage 3: Rate Limiting

Even a stabilized recommendation can ask for a big jump. If you're at 3 pods and Stage 2 says 20, seventeen new pods would start at the same moment, all pulling images, opening connections, and warming up at once.

### Cap How Fast Replicas Can Change

Rate limiting works with **policies**: rules that limit how many replicas can be added or removed within a time window. Think of it as a speed limit: even if the destination is far away, you can only drive so fast.

Each policy has three parts:

- **Type**: `Pods` (an absolute number) or `Percent` (a share of the replica count)
- **Value**: how much change is allowed
- **Period**: the time window to measure against, in seconds

**Example with Pods** (outside our running example): "Max +4 pods per 60 seconds." If you already added 2 pods in the last 60 seconds, you can only add 2 more this tick.

**Example with Percent:** "Max +50% per 60 seconds." If you started the period at 10 pods, you can scale up to at most 15 (10 × 1.5). The HPA rounds up here, so even a single pod can grow: `ceil(1 × 1.5) = 2`.

### Period Start Replicas

Both examples count from the start of the period, not from the current replica count. That starting point is the **period start replicas**, and the HPA finds it by rewinding through its recent scale events:

```
periodStartReplicas = currentReplicas
                    - replicasAddedInPeriod
                    + replicasDeletedInPeriod
```

Our seven pods need a bit of history for this: they were six until one tick ago, when the HPA added the seventh. Assume it was ready at once and already carries its share of the load. Call the current tick 0s, so that step happened at −15s. Rewinding gives 7 current − 1 added + 0 removed = 6 at the start of the 60-second period. With +1 pod per 60 seconds, the most the HPA may run right now is 6 + 1 = 7. The budget is used up, so the 10 from Stage 2 is cut to 7.

![Rate limiting staircase diagram](../../../../assets/2026/03/hpa-rate-limiting.svg)

The staircase shows the next two minutes. Stage 1 asks for 10 pods (dashed line), but the replicas climb one step at a time: 7, 8, 9. The dots are ticks. Rate limiting has no timer of its own. At every tick it looks back over the policy's `periodSeconds`, and as long as a +1 lies inside those 60 seconds, the count doesn't move. The step from −15s drops out at 45s and frees the budget for one pod. That pod uses it up again until 105s.

### Multiple Policies and selectPolicy

You can define several policies per direction. The `selectPolicy` field controls how they combine:

- **Max** (default): pick the most permissive policy, the one that allows the most change
- **Min**: pick the most restrictive policy, the one that allows the least change
- **Disabled**: turn off scaling in this direction entirely

---

## Stage 4: Clamping

After the formula, stabilization, and rate limiting have all had their say, clamping enforces the hard bounds:

```
actual = max(minReplicas, min(maxReplicas, rateLimitedValue))
```

If the pipeline computed 14 pods but `maxReplicas` is 10, the result is 10. If it computed 0 but `minReplicas` is 1, the result is 1. Our 7 lies between the two bounds and passes through unchanged.

![Clamping number line with min/max bounds](../../../../assets/2026/03/hpa-clamping.svg)

### Clamping Is Applied Last

This ordering matters. Picture a different day: seven pods, stable for a while, suddenly hit 100% CPU, and the scale-up limit is the default +100% per 15 seconds instead of our +1 pod per minute. The formula says `ceil(7 × 100/50) = 14`, stabilization confirms 14, and rate limiting allows 14 (double the 7). Only at the very end does clamping say "nope, max is 10."

The consequence: **the stabilization window still remembers that 14.** It stores the raw recommendation, not the clamped one. So even when the load falls again, the 14 holds off any scale-down until it has left the window. Clamping doesn't erase the signal. It only keeps the actual replica count within bounds.

One exception to the ordering: if the *current* replica count is already outside the bounds (say you lowered `maxReplicas`), the HPA skips the pipeline and goes straight to the bound.

---

## The Full Pipeline

Every tick, the HPA runs all four stages in sequence. Three things carry over to the next tick: the final replica count (the new `currentReplicas`), the window of recommendations from Stage 2, and the scale events from Stage 3.

![Full HPA pipeline with feedback loop](../../../../assets/2026/03/hpa-full-pipeline.svg)

### Tracing a Single Tick

Here are all four stages in one go, for the tick we called 0s: 7 pods at 70% CPU, a target of 50%, the settings from Stage 1, and the step from 6 to 7 pods at −15s.

1. **Stage 1:** `ceil(7 × 70/50) = ceil(9.8) = 10` → recommendation = 10
2. **Stage 2:** The scale-up window is 0 seconds, so it holds only the current recommendation: its minimum is 10. The current count of 7 is below that and goes up to 10. The scale-down window also holds older, lower recommendations, but it only matters when scaling down. → stabilized = 10
3. **Stage 3:** The +1 at −15s lies inside the last 60 seconds, so period start replicas are 6 and the limit is 6 + 1 = 7. The 10 is cut to 7. → rate limited = 7 (no change, the budget is used up)
4. **Stage 4:** 7 lies between the bounds of 1 and 10. → actual = 7

### The Next Two Minutes

One tick where nothing happens is only half the story. Assume the total load stays at the 490% from Stage 1, and that every new pod is ready by the next tick and takes its share, as the seventh did. Stages 2 and 4 pass everything through in these two minutes, so the table shows only what Stage 1 asks for and what Stage 3 allows, which is the new replica count:

| Time | Pods | CPU | Stage 1 | Stage 3 |
|------|------|-----|---------|---------|
| 0–30s | 7 | 70% | 10 | 7 |
| 45s | 7 | 70% | 10 | **8** |
| 60–90s | 8 | 61% | 10 | 8 |
| 105s | 8 | 61% | 10 | **9** |
| 120s | 9 | 54% | 9 | 9 |

Three things to notice:

- **The staircase is the rate limit, and that limit is our own.** The formula asks for 10 from the first tick on, but the pods arrive one per minute, each as soon as the previous +1 is 60 seconds old. With the default limit, the HPA would have gone to 10 on the first tick and stayed there.
- **More pods lower the metric.** 490% spread over 8 pods is 61% each, over 9 pods 54% (the HPA drops the decimals). At 8 pods Stage 1 still says `ceil(8 × 61/50) = 10`, because the total load hasn't changed.
- **The HPA stops at 9, not 10.** At 9 pods the ratio is 54 / 50 = 1.08, inside the tolerance band. The formula returns the current count and the scaling is over, one pod short of what it asked for two minutes earlier.

The scale-down window has its say afterwards. At 120s it still holds the tens from the climb, so its maximum (`downLimit`) is 10. Each of them stays for 180 seconds, so even if the load dropped right now, the HPA would not remove a pod until the last one has expired.

Real ticks are not this tidy: whether the +1 from −15s has left the 60-second period at 45s or only at 60s depends on milliseconds.

### And on the Way Down

A minute after the trace ends, at 180s, the load drops. In the diagram, each dot is one tick's recommendation from Stage 1, and the shaded region is our 180-second scale-down window as it stands at 285s.

![Stabilization window with data points](../../../../assets/2026/03/hpa-stabilization-window.svg)

The tens from the scale-up have left the window, but four nines are still inside. The solid line is the window's **maximum**, 9, so the HPA stays at 9 pods although the newest recommendations say 5 or 6. It won't come down until the nines have left the window, at 345s. Then it drops straight to 6, the highest recommendation that is left, because our example sets no rate limit for scaling down.

---

## Which Pods Count

In our trace, every new pod was ready by the next tick. Real pods often take longer, and that is a weak spot of the feedback loop: a new pod counts as a replica before it does any work.

Take the eighth pod, which the HPA adds at 45s. Say it is still starting at 60s and takes no traffic yet, so the seven old pods are still at 70%. Averaged over them alone and multiplied by all 8 replicas, the formula would say `ceil(8 × 1.4) = 12`: two pods more than a tick earlier, although the load hasn't changed.

So the HPA sets two groups of pods aside, those that are **still starting** and running pods **without metrics**, and computes the ratio in two passes:

1. **First pass:** only the remaining pods count. Their ratio decides the direction: up or down.
2. **Second pass:** pods that were set aside come back in at a value that works against that direction, and the ratio is computed again.

Which pods come back, and at what value:

| Pods set aside | When scaling up | When scaling down |
|---|---|---|
| Still starting | count as using nothing | stay left out |
| Running, but without metrics | count as using nothing | count as using their full request |

For our eight pods, the first pass sees seven pods at 70%, a ratio of 1.4: scale up. In the second pass the starting pod comes back at 0%, so the average falls to 61% and the ratio to 1.22. The result is `ceil(8 × 1.22) = 10`, the same 10 as before, not 12.

The second pass can shrink a step, as it does here, or cancel it. It never reverses the direction: if the new ratio lands inside the tolerance band or on the other side of 1.0, nothing scales. That is what keeps slow starters, a JVM warming up or a model loading into memory, from setting off a runaway scale-up.

It also means that our trace doesn't depend on fast pods. The average is 490% spread over 8 pods, whether the eighth already takes its share or not. Even if every new pod needed a minute to start, the HPA would take the same steps at the same times.

The fine print:

- **Still starting** means `Pending` pods and, for CPU, pods that aren't ready yet or only just became ready.
- **Their full request** is 100% of what the pod requested, twice our 50% target. If the target is an absolute value per pod, such as requests per second, these pods count as exactly on target.
- The formula's `currentReplicas` is really the number of pods that went into the average. Usually that is the same number. It differs when pods were left out: pods that are being deleted or have failed never count, and on a scale-down neither do the pods that are still starting. With 10 replicas, 2 of them still starting, and a ratio of 0.8, the result is `ceil(8 × 0.8) = 7`, not 8.

---

## Configuring the Behavior API

Stabilization and rate limiting are both configured in the HPA's `behavior` field. This is the configuration of our example:

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: my-app
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: my-app
  minReplicas: 1
  maxReplicas: 10
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          # Target: 50% of the CPU request
          averageUtilization: 50
  behavior:
    scaleUp:
      # No delay on scale-up (default)
      stabilizationWindowSeconds: 0
      # At most +1 pod per 60s
      policies:
        - type: Pods
          value: 1
          periodSeconds: 60
      # Only one policy, so nothing to choose
      selectPolicy: Max
    scaleDown:
      # Hold scale-down for 3 minutes
      stabilizationWindowSeconds: 180
      # No rate limit on the way down (default)
      policies:
        - type: Percent
          value: 100
          periodSeconds: 15
      selectPolicy: Max
```

### Key Defaults

| Setting | Scale-Up Default | Scale-Down Default |
|---------|------------------|--------------------|
| Stabilization Window | 0s (immediate) | 300s (5 minutes) |
| Policies | +4 pods/15s, +100%/15s | −100%/15s |
| Select Policy | Max | Max |

These defaults fill in whatever you leave out of `behavior`.

The asymmetric defaults reflect Kubernetes' philosophy: **scale up quickly** (don't lose traffic) but **scale down cautiously** (don't kill pods you might need in a minute). With them, Stage 3 holds a scale-up back only if the count has to more than double within 15 seconds.

### Without a `behavior` Block

If you leave out the whole block, the controller takes an older, simpler path. In most ways it works the same: a single tick adds at most as many pods as are already running (or enough to reach 4), and a scale-down waits for five minutes.

The difference shows after a short spike. The older path uses the highest recommendation of the last five minutes in **both** directions, so it keeps climbing toward a spike that is already over. Say you have 4 pods and a `maxReplicas` of 20. One tick asks for all 20, and on the next tick the load is back to normal. Without `behavior`, the HPA still goes to 8, 16, and then 20. With the defaults, it stops at 8, because scaling up only looks at the current recommendation.

Any `behavior` block switches to the path this article describes, even an empty one: `behavior: {}` fills in all the defaults.

---

## Finding the Stage in Your Cluster

`kubectl describe hpa my-app` shows what the last tick decided. For our tick at 0s, and pods that request one full CPU each, these are the lines that matter, with the messages left out:

```text
Metrics:                                               ( current / target )
  resource cpu on pods  (as a percentage of request):  70% (700m) / 50%
Deployment pods:       7 current / 7 desired
Conditions:
  Type            Status  Reason
  ----            ------  ------
  AbleToScale     True    ReadyForNewScale
  ScalingActive   True    ValidMetricFound
  ScalingLimited  True    ScaleUpLimit
```

`ScaleUpLimit` is Stage 3 at work. Two other lines are easy to misread. `desired` is the result after all four stages, here 7: the 10 that Stage 1 asked for doesn't appear anywhere. And `ReadyForNewScale` only means that Stage 2 changed nothing, although its message claims that "recommended size matches current size".

Stage 2 gives its reason under `AbleToScale`, Stages 3 and 4 give theirs under `ScalingLimited`:

| Reason | What holds the count |
|--------|----------------------|
| `ScaleUpStabilized`, `ScaleDownStabilized` | Stage 2: the window |
| `ScaleUpLimit`, `ScaleDownLimit` | Stage 3: a policy |
| `TooManyReplicas`, `TooFewReplicas` | Stage 4: `maxReplicas`, `minReplicas` |

On a tick that scales, `SucceededRescale` takes the place of Stage 2's reason.

If you see none of these and still nothing scales, look at Stage 1:

- **The metric is within 10% of its target.** That is the tolerance band.
- **The metric is further off.** Pods that are starting or have no metrics may have [cancelled the step](#which-pods-count). On the way down, it can also be a second metric that still needs the pods (the message of `ScalingActive` names it), or the rounding: at 3 pods and a ratio of 0.8, `ceil(3 × 0.8)` is still 3.
- **`ScalingActive` is `False`.** Stage 1 has nothing to work with, and the reason says why, for example `FailedGetResourceMetric`.

And if `current` already shows the count you expected, the HPA has done its part. That number is the replica count set on the Deployment, not the number of ready pods: you're waiting for the new pods to start.

---

## Summary

If your HPA scales later, slower, or less than you expected, check these four stages first:

| Stage | Input | Output | Purpose |
|-------|-------|--------|---------|
| **1. Formula** | Metric value, current replicas | Recommendation | How many pods does the math say we need? |
| **2. Stabilization** | Recommendation + window of earlier ones | Stabilized value | Is it safe to act on this, or is it noise? |
| **3. Rate Limiting** | Stabilized value + scale events | Rate-limited value | How fast are we allowed to get there? |
| **4. Clamping** | Rate-limited value | Actual replicas | Are we within [min, max] bounds? |
