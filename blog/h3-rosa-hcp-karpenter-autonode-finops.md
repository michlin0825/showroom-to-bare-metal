---
title: "Cutting Elastic OpenShift Burst Spend by 45%: Running Karpenter AutoNode Side-by-Side With Cluster Autoscaler on ROSA HCP"
published: true
description: "Live 50-pod dual-lane autoscaling benchmark on AWS ROSA HCP 4.22.25 comparing Cluster Autoscaler (453s across 5 On-Demand m5.xlarge nodes) against hosted Red Hat build of Karpenter AutoNode (210s across 2 Spot 2xlarge nodes, 45% lower burst spend / 17.2% lower total vs. CA / 53% lower total vs. static peak, 138s PDB-safe consolidation, 144s drain, 2.1 TB EBS reclaimed) — plus CLUSTERS-MGMT-400 proof and 4 real AutoNode traps."
tags: aws, kubernetes, openshift, finops
series: "AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/h3-cover.png
---

Fixed OpenShift node pools force platform teams into an expensive trade-off: pay for peak compute 24/7, or wait more than seven minutes while fixed-shape Cluster API MachinePools catch up to sudden bursts. Even when teams add dynamic autoscalers, running two controllers without strict scheduling boundaries triggers duplicate EC2 launches and wasted cloud spend.

Building on Steve Mirman's October 1, 2026 IBM & Red Hat on AWS Blog pattern — [*"Running Cluster Autoscaler and Karpenter side by side on ROSA with HCP"*](https://aws.amazon.com/blogs/ibm-redhat/running-cluster-autoscaler-and-karpenter-side-by-side-on-rosa-with-hcp/) — we raced **Cluster Autoscaler** and hosted **Red Hat build of Karpenter (AutoNode)** head-to-head during a live 50-pod burst on private **Red Hat OpenShift Service on AWS with Hosted Control Planes (ROSA HCP)** 4.22.25, adding wall-clock telemetry, 50 → 10 → 0 PDB consolidation timings, flat-vCPU ROSA Spot billing math, and a live **OpenShift Cluster Manager (OCM)** 2-worker floor proof.

In our single-run capture, AutoNode finished in **3m 30s (210s)** on 2 Spot nodes versus **7m 33s (453s)** across 5 On-Demand nodes, drained idle burst compute to zero in **144s** while deleting **2.1 TB** of root EBS, and cut elastic burst-lane spend **45.4%** below Cluster Autoscaler (**17.2%** lower total cluster bill vs. CA; **53%** lower total vs. 24×7 static peak).

*(Part 03 of our "AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet" series — written to stand completely on its own, detailing dual-lane elastic compute, live Spot bin-packing math, and real scale-to-zero boundaries on AWS.)*

---

## 1. Why Fixed Node Pools Overbill — and Why Hosted AutoNode Changes the Math

Traditional ROSA HCP MachinePools reconcile under the hood through **Cluster API (CAPI) `MachineDeployment` and `AWSMachineTemplate` resources** managed by HyperShift (launching individual EC2 instances per AZ rather than EKS-style AWS Auto Scaling Groups), driven by Cluster Autoscaler. Each pool maps to a single Availability Zone and one fixed EC2 instance shape such as m5.xlarge. That rigidity creates two recurring FinOps leaks:

- **Headroom Stranding on Fixed Shapes:** Once OpenShift DaemonSets and **Red Hat Enterprise Linux CoreOS (RHCOS)** kubelet reservations take their slice of a 4-vCPU m5.xlarge node, leftover capacity rarely aligns neatly with incoming pod requests — forcing sequential scale-up waves and extra On-Demand nodes.
- **Locked Cooldown and Idle Burn:** Cluster Autoscaler waits roughly 10 minutes before retiring an unneeded node, and on ROSA HCP Red Hat marks `--scale-down-unneeded-time` as Classic-only — keeping On-Demand compute and OpenShift worker subscriptions ticking long after a spiky batch or CI job finishes.

Starting in **OpenShift 4.22.0** — requiring `rosa` CLI 1.2.61 or later per [Red Hat's ROSA HCP documentation](https://docs.redhat.com/en/documentation/red_hat_openshift_service_on_aws/4) — ROSA HCP introduces **AutoNode** (the Red Hat build of Karpenter) as a managed capability, which is why we standardized this series on 4.22.25 rather than 4.20. Unlike self-hosted Karpenter on DIY Kubernetes, where platform teams operate controller pods on their own worker nodes, upgrade CRDs manually, and guard against Karpenter evicting its own host, **ROSA HCP hosts Karpenter AutoNode directly inside Red Hat's managed Hosted Control Plane** for the same flat $0.25/hour control plane fee.

> **Live Build Context at a Glance**
> - **Cloud Footprint:** Private ROSA HCP 4.22.25 running Kubernetes v1.35.10 in Workload member account 222222222222 (us-east-1, VPC 10.2.0.0/16 across us-east-1a and us-east-1b), accessed via a zero-public-IP SSM Bastion (`--private --default-ingress-private`). Control plane provisioned in 13m 02s with 2× m5.xlarge untainted baseline workers (workers-0 and workers-1).
> - **Controlled Benchmark & Scope Honesty:** Both lanes ran identical UBI 9 Minimal Deployments requesting 250m CPU and 256Mi memory per pod (12.5 vCPU total for 50 pods), guarded by PodDisruptionBudgets (`maxUnavailable: 1`) and soft zone spread. Timings below are from a **single live benchmark run (n = 1)** — exact EC2 launch seconds vary across AZs and time of day, while the 4-minute divergence stems deterministically from the 4 × 12 = 48 < 50 fixed-shape bin-packing wave math shown in Section 3. Spot resilience was exercised live through 4-family Spot diversification and On-Demand fallback, with remaining production hardening guardrails detailed in Section 6.

Figure 1 maps how the Hosted Control Plane orchestrates three strictly isolated compute lanes inside our private VPC without cross-lane scheduling collisions:

![ROSA HCP 4.22.25 Dual-Lane Compute Architecture](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h3/00-h3-karpenter-lanes-hcp-arch.png?v=3)

*Figure 1: Three-lane compute architecture on ROSA HCP 4.22.25 — Red Hat's Hosted Control Plane runs both Cluster Autoscaler and Karpenter AutoNode with zero worker overhead, cleanly separating Lane 0 (untainted platform base), Lane 1 (fixed m5.xlarge CAPI MachineDeployments), and Lane 2 (right-sized Karpenter Spot/On-Demand instances).*

> **Key Takeaway:** Hosting Karpenter AutoNode inside the ROSA HCP control plane eliminates controller node overhead and upgrade toil while giving burst workloads direct, multi-family EC2 Fleet bin-packing.

---

## 2. Executive Scoreboard: Live 50-Pod Burst & Monthly FinOps Math

Before diving into controller mechanics and live terminal proofs, Figure 2 puts our measured 50-pod telemetry side by side with an auditable monthly FinOps model at public us-east-1 list rates ($0.25/hour HCP, $0.192/hour m5.xlarge EC2, $0.171 per 4 vCPU/hour ROSA On-Demand license, and a 60% Spot EC2 discount):

![Live 50-Pod Burst Telemetry and Monthly ROSA HCP FinOps Model](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h3/01-h3-burst-latency-and-finops-chart.png?v=2)

*Figure 2: Panel A summarizes live measured timings across all four benchmark phases; Panel B models monthly cluster compute and ROSA spend for an 8-hour/day business burst (240 hours/month active, 490 hours/month idle) across four operating postures.*

| Benchmark Phase / Metric | Cluster Autoscaler (steady-1a/1b) | Karpenter AutoNode (burst-spot) | Observed Advantage |
| :--- | :---: | :---: | :--- |
| **First Node Ready (RHCOS Join)** | 186s (3m 06s) | 170s (2m 50s) | 16s faster initial join |
| **All 50/50 Pods Ready** | 453s (7m 33s) | **210s (3m 30s)** | **2.16× faster end-to-end** |
| **Peak EC2 Footprint & Pricing** | 5× m5.xlarge On-Demand (20 vCPU) | **m6i.2xlarge + m5.2xlarge Spot (16 vCPU)** | **20% fewer vCPUs + Spot EC2** |
| **Cross-Lane Pod Leaks** | 0 | 0 | 100% clean taint isolation |
| **PDB-Safe Shrink (50 → 10 Pods)** | ~10m+ CA cooldown | **138s (2m 18s) · 10/10 PDB healthy** | 16 → 8 vCPU with 0 drops |
| **Drain to Zero (10 → 0 Pods)** | ~10–12m idle wait | **144s (2m 24s) · 0 nodes · 0 EBS** | Fast reclamation of compute & disk |

One FinOps nuance separates ROSA HCP from raw EKS and deserves explicit attention: **AWS Spot discounts the EC2 half of the bill by roughly 60%, while Red Hat's $0.171 per 4 vCPU/hour OpenShift subscription stays flat on Spot instances.** That billing reality makes Karpenter AutoNode doubly valuable: packing 50 pods onto 16 vCPUs instead of 20 vCPUs cuts OpenShift subscription spend on the burst lane by **20%** immediately, and draining back to zero in 144 seconds stops both AWS EC2 and Red Hat hourly meters together.

Modeling an 8-hour/day business burst (240 hours/month active, 490 hours/month idle) at public us-east-1 list rates reconciles the monthly economics across both the elastic burst lane and the full cluster:

| Operating Posture (us-east-1 List Rates) | Fixed 2-Worker Base | Elastic Burst Lane | Monthly Total | Savings vs. Static Peak / vs. CA |
| :--- | :---: | :---: | :---: | :--- |
| **Static Peak 24×7** (7× m5.xlarge OD, 730h) | $712 ($0.98/hr) | $1,325 (5 OD × 730h) | **$2,037/mo** | Baseline |
| **Cluster Autoscaler Burst** (2 base + 5 OD × 240h) | $712 ($0.98/hr) | $436 (20 vCPU OD) | **$1,148/mo** | **44% lower** total vs. Static Peak |
| **Karpenter AutoNode Spot** (2 base + 16 vCPU Spot × 240h) | $712 ($0.98/hr) | **$238** (**45.4% lower** vs. CA) | **$950/mo** | **53% lower** total vs. Static Peak (**17.2% lower** total vs. CA) |
| **AutoNode Spot + 3-Yr Commit** (3-yr ROSA + EC2 SP on base) | ~$442 | **$238** (16 vCPU Spot) | **~$680/mo** | **67% lower** total vs. Static Peak |

> **Denominator & Scope Clarity (Public us-east-1 List Rates, Dec 2026 — Illustrative Estimate, Not a Project Quote):**
> - **Reconciling the three savings figures:** Cluster Autoscaler alone captures **44%** total savings vs. 24×7 static peak ($2,037 → $1,148). Switching the elastic burst lane from CA On-Demand to Karpenter Spot trims **burst-lane spend by 45.4%** ($436 → $238) and **total cluster spend by 17.2%** ($1,148 → $950, or **53%** below static peak), with fixed 2-worker base dilution shrinking on larger burst ratios.
> - **Scope boundaries:** Identical fixed VPC networking (such as 3-AZ NAT Gateways at ~$99/month) and private negotiated discounts are excluded from all always-on rows. Adding an arm64 AWS Graviton NodePool trims hourly EC2 spend up to 20% further for multi-arch images; for dedicated 220-hour/month Dev/Test clusters, overnight IaC teardown drops spend to **$215/month** base-only or **~$304/month** with 90 hours of Spot bursts (Section 5).

> **Key Takeaway:** On ROSA HCP, Spot discounts EC2 compute while OpenShift licensing tracks total vCPUs — so Karpenter's tighter vCPU bin-packing and 144-second scale-down save both AWS and Red Hat dollars simultaneously.

---

## 3. Pillar 1: Racing Cluster Autoscaler vs. Hosted Karpenter AutoNode

To understand why two autoscalers running inside the same Hosted Control Plane finished more than four minutes apart, it helps to trace what physically happens the moment 50 pods go Pending in each lane.

### How Each Controller Provisions Capacity

1. **Cluster Autoscaler (`steady-1a` and `steady-1b`):** Scans Pending pods, checks which OCM MachinePool labels and taints match, and increments the backing Cluster API `MachineDeployment` (`AWSMachineTemplate`) desired replica count in steps of fixed m5.xlarge nodes. Because each pool is locked to one 4-vCPU shape, any mismatch between nominal vCPU and post-DaemonSet allocatable capacity forces a second scale-up cycle after the first batch boots.
2. **Hosted Karpenter AutoNode (`burst-spot`):** Evaluates the aggregate CPU, memory, and topology constraints of all 50 Pending pods in one pass, queries real-time EC2 Spot availability across our 4 allowed instance families (`c6i`, `m6i`, `m5`, `r6i`) and sizes (`xlarge`, `2xlarge`), and calls the AWS EC2 Fleet API directly to launch the cheapest right-sized nodes across both Availability Zones.

### Live 50-Pod Burst Results and the Per-Node Allocatable-Tax Math

At t=0, we scaled both steady-app and burst-app from 0 to 50 replicas concurrently. The arithmetic behind the four-minute gap comes down to OpenShift's per-node allocatable tax:

- **Total Workload Demand:** 50 pods × 250m CPU = **12.5 vCPU** requested in each lane.
- **Fixed m5.xlarge Lane (4 vCPU/node):** After RHCOS kubelet reservations and OpenShift DaemonSets take roughly 1 vCPU per node, each m5.xlarge fits only **12** workload pods. Paying that per-node tax 4 times across 4 nodes yields **4 × 12 = 48** pods — stranding pods #49 and #50 and forcing a second CAPI MachineDeployment scale-up wave for node #5 (20 vCPU total).
- **Karpenter 2xlarge Lane (8 vCPU/node):** Paying the same ~1 vCPU per-node tax only **twice** across one m6i.2xlarge and one m5.2xlarge leaves roughly 14 allocatable vCPUs — placing all 50 pods in a single wave on 16 Spot vCPUs.

Watching the live second-by-second telemetry log (`h3-burst.log`) makes that divergence unmistakable:

| Elapsed Time | Karpenter AutoNode (Spot 2xlarge) | Cluster Autoscaler (On-Demand m5.xlarge) |
| :--- | :--- | :--- |
| **t = 170s** | 1st Spot node joins (**6/50 pods Ready**) | 0 nodes joined (0/50 Ready) |
| **t = 186s** | **2 Spot nodes live (27/50 pods Ready)** | 1st m5.xlarge joins (**0/50 Ready**) |
| **t = 210s (3m 30s)** | **50/50 pods Ready** (m6i.2xlarge + m5.2xlarge) | 12/50 pods Ready on 1 node |
| **t = 255s → 453s** | Already complete (idle wait before shrink) | Reaches **48/50** on 4 nodes at 255s, stays flatlined through 444s (**189s / 3m 09s stalled**) waiting on Wave 2 node #5, finishes **50/50 at 453s (7m 33s)** |

In the peak-burst terminal capture below, verify the two heterogeneous Spot NodeClaims (m6i.2xlarge in us-east-1a and m5.2xlarge in us-east-1b) running cleanly alongside the five fixed steady nodes and two untainted platform baseline nodes:

![Live Peak 50-Pod Burst Showing Karpenter Spot NodeClaims Alongside Fixed Steady Nodes](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h3/02-h3-live-karpenter-burst-nodeclaims.png?v=2)

*Figure 3: Live `oc get nodeclaims` and node summary at peak 50+50 pod burst — Karpenter AutoNode right-sized into m6i.2xlarge (us-east-1a) and m5.2xlarge (us-east-1b) Spot nodes, while Cluster Autoscaler launched 5 fixed m5.xlarge nodes across both zones.*

Switching to the Workload AWS EC2 Console (account 222222222222) at peak, look at the **Instances (10)** counter and the far-right **Instance lifecycle** column — confirming `spot` on both Karpenter 2xlarge instances versus On-Demand (`-`) across all five steady-1a/1b and two workers-0/1 nodes:

![AWS EC2 Console at Peak Burst Showing Spot Karpenter Instances Alongside On-Demand Fixed Pools](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h3/05-h3-live-aws-ec2-spot-vs-fixed-lanes.png)

*Figure 4: Workload AWS EC2 Console (222222222222, us-east-1) at peak 50+50 burst — 10 Running instances showing both Karpenter Spot 2xlarge VMs (ip-10-2-10-14 and ip-10-2-11-60) alongside 5 On-Demand steady-1a/1b nodes, 2 baseline workers-0/1 nodes, and the t3.micro SSM Bastion.*

### Live PDB-Safe Consolidation (50 → 10 → 0)

Fast scale-out solves only half the FinOps equation; retiring underutilized nodes without dropping live traffic solves the other half. With `consolidationPolicy: WhenEmptyOrUnderutilized` and `consolidateAfter: 30s` configured on burst-spot, we stepped burst-app down from 50 to 10 replicas while enforcing PodDisruptionBudget `maxUnavailable: 1` (requiring at least 9 of 10 pods healthy at every poll):

- **50 → 10 Consolidation (138s):** Karpenter drained and terminated the us-east-1a m6i.2xlarge node (releasing its 300 GiB root volume), consolidating all 10 pods onto m5.2xlarge (shrinking burst capacity from 16 to 8 vCPUs) while keeping `min_PDB_healthy` at **10/10** across all 18 telemetry polls — zero pod disruptions.
- **10 → 0 Scale-to-Zero (144s):** Scaling burst-app to 0 triggered immediate empty-node reclamation; the Kubernetes Node object vanished at **138s**, and the `NodeClaim` finalized EC2 instance termination at **144s (2m 24s)**, releasing the second 300 GiB root volume (600 GiB total across the Karpenter lane).

In the aligned CSV telemetry below, confirm every phase across both autoscalers end-to-end:

![Live Aligned Telemetry Table Across Burst, PDB Consolidation, and Drain to Zero](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h3/03b-h3-live-karpenter-pdb-consolidation-50to10to0.png?v=2)

*Figure 5: Live telemetry summary from `h3-burst-latency.csv` verifying 453s (5 On-Demand nodes) vs. 210s (2 Spot nodes), 138s PDB-safe shrink (50 → 10 on 1 Spot node), and 144s full reclamation (10 → 0).*

> **Key Takeaway:** Right-sizing across instance families eliminates the multi-wave fixed-shape tax that cost Cluster Autoscaler four extra minutes, while PDB-aware consolidation reclaims idle capacity in under three minutes with zero service disruption.

---

## 4. Pillar 2: Dual-Lane Isolation & Four Live AutoNode Battle Scars

Running Cluster Autoscaler and Karpenter AutoNode in the same cluster without hard scheduling boundaries is a classic FinOps footgun. If a Pending pod carries no `nodeSelector` or toleration, **both** controllers observe the unschedulable pod simultaneously — Cluster Autoscaler increments its MachineDeployment while Karpenter calls EC2 Fleet, leaving the cluster paying for duplicate nodes.

### Activating AutoNode and Enforcing Zero Cross-Lane Races

We eliminated races completely using symmetric `NoSchedule` taints and matching pod selectors across our two workload lanes, leaving workers-0 and workers-1 untainted strictly for OpenShift platform components:

- **Lane 1 (steady-1a / steady-1b):** Taint `lane=steady:NoSchedule` + label `lane=steady`; steady-app pins `nodeSelector: { lane: steady }` with a matching toleration.
- **Lane 2 (burst-spot):** Taint `lane=burst:NoSchedule` + label `lane=burst`; burst-app pins `nodeSelector: { lane: burst }` with a matching toleration and soft zone spread (`whenUnsatisfiable: ScheduleAnyway`) so 50 pods balance across us-east-1a and us-east-1b while still letting Karpenter pack 10 pods back onto a single node during consolidation.

On the AWS IAM side, our Karpenter controller role trusts `system:serviceaccount:kube-system:karpenter` via the cluster's Managed OIDC provider, attaches `ROSAKarpenterControllerPolicy`, and carries the required tag `red-hat-managed=true`. Enabling hosted AutoNode and provisioning the symmetric Cluster Autoscaler pools then takes two `rosa` commands:

```bash
# Enable hosted Karpenter AutoNode on ROSA HCP 4.22+
rosa edit cluster -c rosa-h3 \
  --autonode=enabled \
  --autonode-iam-role-arn "$KARPENTER_ROLE_ARN" --yes

# Create symmetric 2-AZ Cluster Autoscaler pools (repeated for steady-1b)
rosa create machinepool -c rosa-h3 --name steady-1a \
  --instance-type m5.xlarge --subnet "$SUBNET_1A" \
  --enable-autoscaling --min-replicas 0 --max-replicas 4 \
  --labels "lane=steady" --taints "lane=steady:NoSchedule"
```

Next, here is the core custom `OpenshiftEC2NodeClass` and `NodePool` pairing we ran live on ROSA HCP 4.22.25 — including the `limits` runaway-spend guardrail and the exact schema details unpacked right below:

```yaml
apiVersion: karpenter.hypershift.openshift.io/v1
kind: OpenshiftEC2NodeClass
metadata:
  name: burst-spot-class
spec:
  version: "4.22.25"
  metadataOptions:
    httpTokens: Required
  subnetSelectorTerms:
    - tags:
        karpenter.sh/discovery: rosa-h3
  securityGroupSelectorTerms:
    - tags:
        karpenter.sh/discovery: rosa-h3
  tags:
    Project: track-h-rosa
    Lab: h3
---
apiVersion: karpenter.sh/v1
kind: NodePool
metadata:
  name: burst-spot
spec:
  template:
    metadata:
      labels:
        lane: burst
    spec:
      nodeClassRef:
        group: karpenter.k8s.aws
        kind: EC2NodeClass
        name: burst-spot-class
      taints:
        - key: lane
          value: burst
          effect: NoSchedule
      requirements:
        - key: karpenter.sh/capacity-type
          operator: In
          values: ["spot", "on-demand"]
        - key: kubernetes.io/arch
          operator: In
          values: ["amd64"]
        - key: karpenter.k8s.aws/instance-family
          operator: In
          values: ["c6i", "m6i", "m5", "r6i"]
        - key: karpenter.k8s.aws/instance-size
          operator: In
          values: ["xlarge", "2xlarge"]
  limits:
    cpu: "32"
    memory: 128Gi
  disruption:
    consolidationPolicy: WhenEmptyOrUnderutilized
    consolidateAfter: 30s
```

During the peak 50+50 burst, our programmatic pod-to-node audit verified **0 cross-lane leaks** in either direction alongside `burst-spot-class` (Ready=True) and the exact `karpenter.sh/discovery=rosa-h3` tags on both private subnets and the worker Security Group:

![Live Dual-Lane Isolation Verification, OpenshiftEC2NodeClass Status, and Discovery Tags](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h3/03-h3-live-dual-lane-isolation-and-tags.png?v=2)

*Figure 6: Live dual-lane isolation audit confirming zero cross-lane leaks across all 100 burst pods, custom `burst-spot-class` (4.22.25, Ready=True) vs. `default` (False), and explicit `karpenter.sh/discovery=rosa-h3` tags on both private subnets and the worker Security Group.*

### Live Battle Scar #1: PascalCase IMDSv2 Enum on OpenshiftEC2NodeClass

- **Symptom:** Applying our custom `OpenshiftEC2NodeClass` with upstream Karpenter's lowercase `httpTokens: required` failed admission immediately with `Unsupported value: "required": supported values: "Required", "Optional"`.
- **Cause:** OCM MachinePools (`ec2_metadata_http_tokens: "required"`), upstream AWS Karpenter (`EC2NodeClass`), and Terraform (`aws_instance`) all accept lowercase `"required"`, whereas Red Hat's HyperShift CRD (`karpenter.hypershift.openshift.io/v1`) enforces PascalCase OpenAPI enums.
- **Fix / Production Alternative:** We set `httpTokens: Required` — a quick `oc explain openshiftec2nodeclass.spec.metadataOptions` or `oc apply --dry-run=server` check catches this before deployment.

### Live Battle Scar #2: Silent Dry-Run Blind Spot on the Two-CRD AutoNode Bridge

- **Symptom:** Although Red Hat's official ROSA AutoNode docs specify `group: karpenter.k8s.aws` and `kind: EC2NodeClass` in `NodePool.spec.template.spec.nodeClassRef`, authoring `OpenshiftEC2NodeClass` by muscle memory passes `oc apply --dry-run=server` cleanly (because cloud-agnostic `NodePool` accepts arbitrary group strings at admission) and then stalls silently with `Warning: Failed resolving NodeClass` even after `burst-spot-class` reports `Ready=True`.
- **Cause:** On ROSA HCP AutoNode, HyperShift's controller watches `OpenshiftEC2NodeClass` (`karpenter.hypershift.openshift.io/v1`) and **automatically mirrors it** into an upstream `EC2NodeClass` (`karpenter.k8s.aws/v1`) of the same name. Upstream Karpenter's NodePool reconciler resolves `karpenter.k8s.aws` / `EC2NodeClass`, not the HyperShift wrapper CRD.
- **Fix / Production Alternative:** We author custom infrastructure settings in `OpenshiftEC2NodeClass`, verify the mirrored object via `oc get ec2nodeclass`, and point `nodeClassRef` strictly to `group: karpenter.k8s.aws` and `kind: EC2NodeClass` matching `metadata.name` rather than relying on `--dry-run=server` alone to catch a wrong `nodeClassRef` group.

### Live Battle Scar #3: Default NodeClass Tag Mismatch and Version Pinning

- **Symptom:** In Figure 6, Red Hat's auto-created default `OpenshiftEC2NodeClass` showed Ready=False (`SecurityGroupsReady=False, SubnetsReady=False`) with `<none>` in the VERSION column.
- **Cause:** Inspecting the live default resource revealed two subtle behaviors. First, it selects subnets via dual tags (`kubernetes.io/cluster/<cluster-id>: '*'` plus `kubernetes.io/role/internal-elb: "1"`) and selects the worker Security Group via `karpenter.sh/discovery: <cluster-id>` — so tagging that same Security Group with `karpenter.sh/discovery=rosa-h3` overwrote its unique AWS tag key. Second, the default class intentionally omits `spec.version` (`VersionNotSpecified`), letting nodes automatically track the Hosted Control Plane release image (4.22.25), whereas pinning `spec.version` on a custom class freezes node versions until updated.
- **Fix / Production Alternative:** When keeping both the default class and custom lanes active together, tag custom subnets and Security Groups with a distinct key such as `karpenter.sh/lane=burst`, add `ignore_changes` on out-of-band subnet tags in Terraform, and leave `spec.version` unset (or govern it via GitOps) if automatic control-plane tracking is desired.

### Live Battle Scar #4: Classic-Only Cluster Autoscaler Lockout on ROSA HCP

- **Symptom:** Running `rosa edit autoscaler` to balance multi-AZ MachinePools failed immediately — and checking `rosa edit autoscaler --help` on `rosa` 1.2.68 surfaced an operational gap rarely mentioned in migration decks.
- **Cause:** On ROSA HCP, Red Hat marks nearly every Cluster Autoscaler tuning flag — including `--scale-down-unneeded-time`, `--scale-down-utilization-threshold`, `--scale-down-delay-after-add`, `--balance-similar-node-groups`, `--skip-nodes-with-local-storage`, `--min-cores`/`--max-cores`, and `--gpu-limit` — as **Classic-only**: `Only supported for self-hosted (Classic) control plane clusters`. Platform teams cannot shorten Cluster Autoscaler's ~10-minute unneeded-node cooldown on HCP.
- **Fix / Production Alternative:** On ROSA HCP, we rely on Kubernetes `topologySpreadConstraints` to balance multi-AZ MachinePools and move elastic workloads onto Karpenter AutoNode whenever customer-controlled `consolidateAfter: 30s` reclamation or custom resource limits matter.

> **Key Takeaway:** Symmetric taints eliminate dual-autoscaler races, verifying the `OpenshiftEC2NodeClass` → `EC2NodeClass` bridge avoids silent NodePool stalls, and Karpenter AutoNode is the only way to unlock custom scale-down timers on ROSA HCP.

---

## 5. Pillar 3: The Real Scale-to-Zero Floor, EBS Storage Proof, & Overnight Dev FinOps

Cloud FinOps slides frequently promise effortless overnight "scale-to-zero" across entire managed OpenShift clusters for $0.25/hour. Because that claim directly affects both overnight Dev/Test budgets and Cross-Region Disaster Recovery planning, we tested **both** tiers live on ROSA HCP 4.22.25 — and verified what happens to EBS root storage underneath.

### Tier A (Burst & Secondary Pools → 0 Nodes + Root EBS Deleted)

After scaling `steady-app` and `burst-app` to 0 replicas, all three workload pools drained cleanly to zero active EC2 instances (`steady-1a`: 0/0-4, `steady-1b`: 0/0-4, and Karpenter `burst-spot`: 0 NodeClaims).

More importantly for AWS billing, running `aws ec2 describe-volumes` across account 222222222222 proved that **only 3 EBS volumes remained** — two 300 GiB volumes for the baseline workers plus one 8 GiB volume for the SSM Bastion. Because ROSA HCP and Karpenter **terminate** idle worker instances rather than stopping them, all **7× 300 GiB (2.1 TB)** of combined ephemeral RHCOS root EBS volumes across our 5 steady and 2 burst nodes (`DeleteOnTermination: true`) disappeared at **$0/hour**.

Compare that against self-managed OpenShift on EC2 using `aws ec2 stop-instances`, where stopped nodes halt EC2 compute yet continue billing roughly $24/month per 300 GiB root EBS volume indefinitely. Only persistent workload PVCs such as `gp3-csi` EBS volumes or EFS file systems continue billing while burst pools sit at zero.

### Tier B (Default Untainted Platform Workers → Live OCM 2-Node Floor)

Next, we probed whether OCM on ROSA HCP 4.22.25 allows shutting down the two untainted baseline worker pools (workers-0 and workers-1) overnight:

1. **Fixed `--replicas 0` on workers-0 and workers-1:** OCM rejected both calls immediately with HTTP 400 (`CLUSTERS-MGMT-400`).
2. **Autoscaling `--min-replicas 0 --max-replicas 0` on workers-1:** Rejected immediately at CLI validation (`max-replicas must be greater than zero`).
3. **Autoscaling `--min-replicas 0 --max-replicas 2` on workers-0 and workers-1:** OCM accepted the configuration update, **yet `current_replicas` remained pinned at 1 per AZ (2 total workers)** because OpenShift's HA platform workloads — Ingress Router, Console, Image Registry, and Prometheus — enforce pod anti-affinity across two untainted worker nodes.

Here is the verbatim CLI and AWS EBS evidence recorded from `h3-scale-to-zero.log`:

```text
ERR: failed to update machine pool 'workers-0' on hosted cluster 'rosa-h3':
  code is 'CLUSTERS-MGMT-400': We need to have at least 2 replicas without taints across all the node pools.
ERR: max-replicas must be greater than zero
# aws ec2 describe-volumes (post scale-to-zero — only 3 volumes remain):
vol-0defd5c483d27f139  300G  in-use   |  vol-0882c023d03b81d68  300G  in-use   |  vol-04d31223233b88080  8G  in-use
```

In the terminal verification capture below, check the bottom two sections showing the verbatim `CLUSTERS-MGMT-400` rejection alongside the **Live EBS Volumes: 3 in-use** audit proving all 7× 300 GiB (2.1 TB) of combined burst and steady root volumes vanished:

![Live Scale-to-Zero Verification Showing Zero Burst Pools, CLUSTERS-MGMT-400 Floor, and 2.1 TB EBS Deletion](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h3/04-h3-live-nonprod-scale-to-zero-idle.png)

*Figure 7: Live ROSA HCP 4.22.25 scale-to-zero audit — steady-1a/1b and Karpenter burst-spot at 0 nodes with 7× 300 GiB (2.1 TB) of combined burst and steady root EBS deleted, alongside OCM's verbatim `CLUSTERS-MGMT-400` 2-worker untainted floor.*

Refreshing the Workload AWS EC2 Console (account 222222222222) right after scale-to-zero delivers the visual CFO proof: **10 Running instances dropped cleanly to 3** — leaving only workers-0, workers-1, and the t3.micro bastion while all 7 burst and steady EC2 instances vanished:

![AWS EC2 Console After Scale-to-Zero Showing Only 2 Baseline Workers and Bastion Remaining](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h3/05b-h3-live-aws-ec2-idle-after-scale-to-zero.png)

*Figure 8: Same AWS EC2 Console view (222222222222) after scale-to-zero — Instances (3) remaining (workers-0, workers-1, and ssm-bastion), confirming all 7 burst and steady VMs terminated cleanly.*

### What This Means for Overnight Dev/Test & DR FinOps

Knowing the exact OCM boundary gives FinOps teams two clear, honest playbooks:

- **Online Production or Shared Staging Clusters:** Keep the 2-worker untainted baseline online ($0.25/hour HCP + 2× m5.xlarge = $0.98/hour, or **$712/month** On-Demand) and scale all burst CPU pools (Part 03) and expensive GPU pools (Part 04) to **$0/hour** whenever idle.
- **Dedicated Ephemeral Dev/Test Clusters:** Leaving an idle 2-worker ROSA HCP cluster alive overnight and across weekends still burns **$712/month** (plus ~$99/month for 3-AZ NAT Gateways). Because our ROSA HCP 4.22.25 control plane provisioned in **13m 02s** via Terraform and `rosa` CLI, scheduled overnight IaC teardown and morning GitOps rebuild drops a 220-hour/month dev cluster (10h/day × 22 workdays) to **$215/month** base-only (**70% lower** than $712/month always-on idle Dev) — or **~$304/month** even with 90 hours/month of 16-vCPU Spot bursts (**85% lower** than $2,037/month static peak). *(This exact live `CLUSTERS-MGMT-400` finding also shapes Cross-Region DR topologies, separating 2-worker Minimal Warm Standby from IaC-rebuilt Backup-and-Restore.)*

> **Key Takeaway:** On ROSA HCP 4.22.25, burst and GPU pools scale all the way to zero nodes and zero root EBS, while OCM strictly enforces 2 untainted baseline workers — making ephemeral IaC teardown the real path to zero-compute Dev/Test nights.

---

## 6. Objective Evaluation Criteria: Greenfield vs. Brownfield Autoscaling

Not every ROSA HCP cluster needs two autoscalers running forever. Matching the autoscaling topology to each cluster's lifecycle avoids unnecessary operational sprawl:

| Topology Option | Control Mechanics | Strengths | Trade-Offs |
| :--- | :--- | :--- | :--- |
| **Option A: Greenfield Karpenter-Only (+ 2-Worker Base)** | 2 untainted baseline workers (`workers-0/1`) + 100% weighted Karpenter NodePools (On-Demand Savings Plan pool + Spot burst pool) | Single autoscaler to govern; fastest bin-packing across all app workloads; lowest vCPU waste | Requires OpenShift 4.22+ from Day 1 and explicit `OpenshiftEC2NodeClass` version governance during upgrades |
| **Option B: Brownfield Dual-Lane (This Lab)** | Existing OCM Cluster Autoscaler pools (`steady-1a/1b`) isolated via symmetric taints from Karpenter AutoNode (`burst-spot`) | Zero-disruption migration path for existing clusters; predictable fixed-shape steady tier + agile Spot burst tier | Requires strict `nodeSelector` + taint discipline across teams so pending pods never trigger both autoscalers |
| **Option C: Cluster Autoscaler Only** | OCM MachinePools (`min=0` on workload pools) without AutoNode | Simplest Day-1 setup; works on older OpenShift 4.18–4.21 clusters before 4.22 AutoNode | Slower multi-wave scaling (453s vs. 210s), fixed instance shape waste, and ~10-minute scale-down lag |

- **Where Option A (Greenfield Weighted Karpenter-Only) Fits Best:** Fits net-new ROSA HCP 4.22+ clusters where platform teams can standardize every application tier onto weighted Karpenter NodePools (routing baseline pods to On-Demand/Savings-Plan pools and spiky jobs to Spot pools) behind the required 2-worker untainted platform base.
- **Where Option B (Brownfield Dual-Lane) Fits Best:** Fits existing enterprise clusters migrating workloads incrementally off fixed MachinePools — or regulated teams mandated to keep core transactional apps on fixed On-Demand instance shapes while offloading batch, CI/CD, and spiky traffic onto Spot via Karpenter AutoNode.

> **Production Guardrails Beyond This Benchmark**
> - **Node Upgrade & Drift Governance:** Pinning `spec.version` on a custom `OpenshiftEC2NodeClass` requires updating that version during cluster upgrades, whereas omitting `spec.version` (`VersionNotSpecified`) tracks the Hosted Control Plane automatically alongside `expireAfter: 720h` node rotation.
> - **Long-Running Jobs & Single-AZ Storage:** Aggressive `consolidateAfter: 30s` suits stateless services and short batch jobs, while long-running batch pods or stateful workloads bound to single-AZ EBS PVCs benefit from setting `karpenter.sh/do-not-disrupt: "true"` and tightening NodePool disruption `budgets` during peak business hours.
> - **Persistent Storage at Zero Nodes:** Terminating idle burst nodes deletes ephemeral 300 GiB RHCOS root volumes ($0/hour), while persistent workload PVCs (`gp3-csi` EBS volumes and EFS file systems) continue billing independently until scaled down or deleted.
> - **Enhanced Spot Interruption Draining & Chaos Drills:** This lab exercised live 4-family Spot diversification and On-Demand fallback; latency-sensitive production tiers pair Spot pools with Red Hat-managed `interruptionQueueName` SQS queues (tagged `red-hat=true`) and periodic AWS Fault Injection Service (`aws:ec2:send-spot-instance-interruptions`) drills.

---

## 7. Whiteboard Mental Model & Five-Point Production Checklist

The mental model we sketch for FinOps and platform architecture reviews is **The 3-Lane Compute Split**:

1. **Lane 0 — Untainted Platform Base (workers-0/1):** Required 2-worker OCM floor hosting OpenShift Ingress, Console, Registry, and Monitoring (committed via 1–3 year EC2 Savings Plans + ROSA contracts).
2. **Lane 1 — Steady Fixed Lane (steady-1a/1b, Optional Brownfield):** Tainted Cluster Autoscaler MachinePools for legacy or fixed-shape steady workloads.
3. **Lane 2 — Elastic Karpenter AutoNode Lane (burst-spot):** Hosted-in-CP Karpenter right-sizing multi-family Spot/On-Demand instances in 210s and draining back to zero nodes and zero root EBS in 144s.

### Five-Point Production ROSA HCP Autoscaling Checklist

1. **OpenShift 4.22+ & Spot IAM Readiness:** Standardizing on OpenShift 4.22+ unlocks hosted AutoNode; tagging the Karpenter IAM controller role with `red-hat-managed=true` and verifying `AWSServiceRoleForEC2Spot` in fresh member accounts prevents Day-1 Spot launch failures.
2. **Two-CRD AutoNode Schema Verification:** Setting PascalCase `httpTokens: Required` on `OpenshiftEC2NodeClass` and pointing `NodePool` `nodeClassRef` to the mirrored `karpenter.k8s.aws` `EC2NodeClass` prevents both admission rejections and silent reconciliation stalls.
3. **Dedicated Custom Discovery Tag Keys:** Tagging custom lane subnets and Security Groups with a distinct key such as `karpenter.sh/lane=burst` keeps Red Hat's auto-created default class (`karpenter.sh/discovery=<cluster-id>`) intact alongside custom classes.
4. **Symmetric Taints, Limits, & PDB Consolidation Safety:** Pairing `NoSchedule` taints with matching pod selectors eliminates cross-lane races, while explicit CPU/memory caps, PodDisruptionBudget `maxUnavailable: 1`, and soft zone spread let `WhenEmptyOrUnderutilized` consolidate cleanly with zero drops.
5. **Overnight FinOps Aligned to the 2-Worker Floor:** Scaling secondary CPU and GPU pools to zero stops compute and ephemeral root EBS charges on always-on clusters, whereas dedicated ephemeral Dev/Test environments reach true zero-compute nights through scheduled IaC teardown and 13-minute ROSA HCP rebuilds.

For cloud OpenShift fleets, does your team run burst workloads on fixed node pools or on Karpenter AutoNode — and how are you handling overnight Dev/Test compute floors?

---

**Series Navigation:** **[← Part 01: Designing Your ROSA HCP Baseline](https://dev.to/michlin0825/from-bare-metal-to-managed-cloud-without-starting-over-designing-your-rosa-hcp-baseline-pgo)** · **[← Part 02: Private ROSA HCP in an AWS SRA Perimeter](https://dev.to/michlin0825/the-only-version-regulated-enterprises-accept-private-rosa-hcp-inside-an-aws-sra-multi-account-3pkk)** · *Part 03 (You Are Here)* · **[Part 04: Elastic AI on ROSA HCP (RHOAI 3.5, KEDA, Karpenter GPUs & Zero-Drop SSE) →](https://dev.to/michlin0825/elastic-ai-on-rosa-hcp-rhoai-35-keda-karpenter-gpus-zero-drop-sse-375k)**

*Full Retina Edition & IaC Note: Read the [Full Retina Edition on GitHub Pages](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h3-rosa-hcp-karpenter-autonode-finops/) to zoom any diagram, AWS EC2 Console capture, or live CLI telemetry cleanly. Key `OpenshiftEC2NodeClass` and `NodePool` snippets are shown inline above; full turnkey Track H automation bundles stay private for live peer and hiring-manager walkthroughs on request, while our permanent open-source declarative IaC showcase remains available in [manifests/lab-a1 through lab-a5](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests).*
