---
title: "From Bare Metal to Managed Cloud Without Starting Over: Designing Your ROSA HCP Baseline"
published: true
description: "Why a $0.10/hr EKS control plane rarely tells the full enterprise story — building a live Multi-AZ AWS ROSA HCP 4.22.25 baseline (12m 59s control plane ready, 2 workers across 2 AZs, 0 master or infra VMs, ~94% idle CPU utilization / ~75% allocatable request headroom), exposing late-2026 onboarding scars (KB 7137057), and modeling Amazon EKS Auto Mode vs. ROSA HCP."
tags: aws, kubernetes, openshift, devops
series: "AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/h1-cover.png?v=3
---

A $0.10 per hour Amazon EKS control plane looks 60% cheaper than managed OpenShift on a slide deck. Once that comparison stretches past Month 15 across a regulated enterprise fleet, non-application virtual machines, a 6× Extended Support jump, and DIY platform engineering headcount shift the total-cost equation sharply — even where raw AWS bills stay close.

In this field walkthrough, we stood up a repeatable **Red Hat OpenShift Service on AWS with Hosted Control Planes (ROSA HCP)** Day-1 baseline on OpenShift 4.22.25 inside a 3-AZ AWS VPC. Our live build hit Control Plane Ready in **12m 59s** (both Multi-AZ workers ready at **15m 48s**, and all 22 cluster operators converged by **20m 59s**) with **only 2 workers across 2 AZs** and **0 master or infra VMs**. Even after Ingress, Monitoring, and Image Registry packed onto those workers, live idle utilization left **~94% CPU and ~73.5% RAM** unused (with roughly **~75% allocatable CPU request headroom** remaining for Kubernetes scheduling).

*(Part 01 of our **AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet** series — written to stand completely on its own, moving from on-premises bare-metal discipline into AWS without abandoning a unified OpenShift operating model.)*

---

## 1. Why Move to Managed Cloud OpenShift at All?

Most enterprise platform teams do not adopt cloud Kubernetes because they dislike their data centers. They adopt it because physical infrastructure moves on procurement calendars while business teams move on quarterly deadlines.

On-premises bare-metal clusters excel when workloads are steady, data-residency rules require physical isolation, or sunk hardware is already amortized. Yet three recurring pressures push even disciplined on-premises OpenShift shops into AWS:

- **The Hardware and GPU Scarcity Bridge:** Physical servers and enterprise GPUs routinely carry 3–6 month lead times. Managed OpenShift on AWS lets teams launch net-new or AI projects in roughly 20 minutes, offload elastic Dev, QA, and Disaster Recovery environments to pay-as-you-go cloud capacity so scarce on-premises servers stay reserved for production, and move workloads back on-premises once physical hardware arrives.
- **Global Reach and Elastic Burst:** Serving regional customers or absorbing seasonal traffic spikes becomes a declarative API call rather than a colocation contract.
- **Commercial AWS Commitment Alignment:** Purchasing ROSA through AWS Marketplace Private Offers can apply toward existing **AWS Enterprise Discount Program (EDP)** commitments (subject to contract and Marketplace cap terms), unlocks 1-year and 3-year service contracts alongside EC2 Compute Savings Plans, and qualifies eligible enterprise migrations for **AWS Migration Acceleration Program (MAP)** funding and complimentary **AWS Optimization and Licensing Assessments (OLA)**.

The strategic trap appears when teams assume moving to AWS means abandoning their on-premises OpenShift operating model — RBAC, Security Context Constraints (SCCs), Operator Lifecycle Manager (OLM), Routes, and GitOps — and standing up a second, completely separate DIY Kubernetes stack on EKS.

Amazon EKS is not the only first-party Kubernetes choice on AWS. **ROSA HCP** closes that divide by running jointly managed OpenShift natively inside AWS, so platform teams keep the exact same security, operator, and GitOps operating model from bare metal to cloud. To measure its real cost floor and provisioning behavior firsthand, we stood up the live baseline summarized below:

> **Live Build Context at a Glance**
> - **Cloud Footprint:** AWS us-east-1 (10.0.0.0/16 3-AZ Bring-Your-Own VPC with 3 per-AZ NAT Gateways), OpenShift 4.22.25 (Kubernetes v1.35.10, RHCOS 9.8, CRI-O 1.35.12), 2× m5.xlarge worker nodes spread across us-east-1a and us-east-1b, AWS Security Token Service (STS) with Red Hat Managed OIDC, zero static IAM keys.
> - **Boundary Honesty:** This Day-1 baseline uses private worker subnets with a public API and Ingress endpoint strictly as a clean evaluation starting point. Regulated production environments lock down both API and Ingress to private-only endpoints inside a zero-IGW Shared VPC with inspected egress (Transit Gateway Appliance Mode + AWS Network Firewall), a separate Ingress DMZ VPC over PrivateLink, and customer-managed KMS keys — the exact hardening we build in Part 02.

---

## 2. Why We Go Straight to ROSA HCP (and Skip ROSA Classic)

Before comparing OpenShift against Amazon EKS, it helps to settle an internal OpenShift question first: why we never build new clusters on legacy **ROSA Classic**.

Under ROSA Classic, every cluster runs its entire brain inside the customer's AWS account: **3 dedicated Control Plane EC2 instances** (defaulting to m5.2xlarge) plus **2 to 3 mandatory Infrastructure ("Infra") EC2 instances** (defaulting to r5.xlarge) for Ingress, Monitoring, and Image Registry. While Red Hat charges $0 in OpenShift licensing on those master and infra nodes, AWS still bills the customer account every hour for all 5 to 6 non-application EC2 virtual machines — creating a substantial fixed EC2 compute floor (7 nodes minimum Single-AZ; 9 nodes minimum Multi-AZ) before the first application container starts. Across 10 or 20 isolated business-unit clusters, that non-app VM floor compounds rapidly.

**ROSA HCP** uses **HyperShift** (OpenShift's hosted control plane architecture) to decouple the control plane cleanly:

![ROSA Classic vs. ROSA HCP Day-1 Baseline Architecture](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/00-h1-rosa-hcp-baseline-arch.png?v=2)

*Figure 1: ROSA Classic's 5–6 mandatory customer-account non-app VMs contrasted against our live ROSA HCP 4.22.25 baseline (0 master VMs, 0 infra VMs, 2 Multi-AZ workers).*

What physically changes on ROSA HCP:

1. **Control Plane Leaves the Customer Account:** Red Hat runs the API server, etcd quorum, and scheduler across **3 Availability Zones** inside Red Hat's own AWS management account and connects to worker nodes over AWS PrivateLink for a flat **$0.25/hour (~$182.50/month)** fee.
2. **Dedicated Infra Nodes Disappear:** Ingress routers, Prometheus, Alertmanager, Thanos monitoring, and Image Registry run directly on regular worker nodes, eliminating the 2–3 separate r5.xlarge Infra VMs and dropping the cluster floor from 7–9 nodes down to **2 worker nodes**.
3. **Control Plane and Worker Lifecycles Decouple:** Upgrades, scaling, and node pool replacement move independently — platform teams patch the hosted control plane first and roll worker pools on their own maintenance calendar.

| Architecture Dimension | ROSA Classic (Legacy) | ROSA HCP (Official Default) |
| :--- | :--- | :--- |
| **Control Plane Nodes in Customer Account** | 3 EC2 VMs (m5.2xlarge, billed as customer EC2, $0 OCP fee) | **0 EC2 VMs** (flat $0.25/hr = ~$182.50/mo, always 3-AZ HA) |
| **Dedicated Infra Nodes in Customer Account** | 2–3 mandatory EC2 VMs (r5.xlarge, billed as customer EC2) | **0 dedicated Infra VMs** (Ingress, Monitoring, Registry share workers) |
| **Minimum EC2 Footprint** | 7 nodes (Single-AZ) / 9 nodes (Multi-AZ) | **2 worker nodes** (Multi-AZ across 2 AZs) / 3 workers (3-AZ prod) |
| **OpenShift Worker Service Model** | Per-4-vCPU worker billing (Red Hat Premium Support bundled) | Per-4-vCPU worker billing (On-Demand or 1Y/3Y Private Offer; Red Hat Premium Support bundled) |
| **Typical Control Plane Provisioning** | ~35–45 minutes | **12m 59s measured live** (20m 59s all 22 operators converged) |

### The Honest Trade-Off: Measuring Platform Pod Overhead on Workers

Removing dedicated Infra nodes is not free magic — those platform pods still consume CPU and memory on the worker pool. Before tearing down our live cluster, we ran `oc adm top nodes` and verified pod placement across `openshift-ingress`, `openshift-monitoring`, and `openshift-image-registry` on our 2× m5.xlarge (4 vCPU / 16 GiB each) baseline:

| Live Worker Node | Availability Zone | HA Platform Pods Confirmed Running | Idle CPU Used | Idle Memory Used | Free Headroom for Apps |
| :--- | :--- | :--- | :---: | :---: | :---: |
| `ip-10-0-10-163.ec2.internal` | us-east-1a | `router-default`, `image-registry`, `prometheus-k8s-1`, `alertmanager-main-1` | **264m (7%)** | **4,050 MiB (27%)** | **~93% CPU / ~73% RAM** |
| `ip-10-0-11-28.ec2.internal` | us-east-1b | `router-default`, `image-registry`, `prometheus-k8s-0`, `alertmanager-main-0`, `thanos-querier` | **202m (5%)** | **3,879 MiB (26%)** | **~95% CPU / ~74% RAM** |

Total Day-0 live utilization across both workers combined came to **466m CPU (~6%) and 7.74 GiB RAM (~26.5%)**, leaving **~94% live idle CPU and ~73.5% RAM** unused (`oc adm top nodes`). *(Important Kubernetes scheduling distinction: live utilization is not the same as scheduler CPU requests. On a 4-vCPU m5.xlarge node, RHCOS kubelet reservations plus OpenShift DaemonSets and platform pod CPU requests reserve roughly **~1 of 4 vCPUs (~25%)**, leaving **~75% allocatable CPU request headroom** for application pods — the exact per-node allocatable tax we measure live during our 50-pod burst in Part 03.)* For small and mid-size clusters, trading ~7.7 GiB of worker RAM and ~1 vCPU of request headroom to eliminate 5 to 6 dedicated Master and Infra EC2 VMs per cluster is an easy win. Only on very high-ingress or heavy user-workload-monitoring production clusters do teams still add a dedicated tainted workload pool to isolate router and Prometheus bursts cleanly.

---

## 3. Structural Cost & Decision Framework: EKS Auto Mode vs. ROSA Classic vs. ROSA HCP

When CFOs and VP Infrastructure leaders evaluate AWS Kubernetes, comparing $0.10/hour (EKS) against $0.25/hour (ROSA HCP) misses three structural mechanics that shape multi-year economics far more than the headline control-plane rate — and pinning speculative 3-year dollar totals quickly drifts with regional rates, private offers, and local salaries. Instead, we separate **verified structural facts** from the **customer-specific dimensions** every team must model with its account team:

1. **The 6× EKS Extended Support Cliff:** Amazon EKS standard Kubernetes support runs **14 months** at **$0.10/hour** (~$73/month). Regulated enterprise clusters that fall past Month 14 automatically enter Extended Support at **$0.60/hour** (~$438/month per cluster — a **6× increase**). By contrast, even-numbered OpenShift releases on ROSA HCP provide **up to 24 months of lifecycle support** (18 months standard plus 6 months of Extended Update Support Term 1 via the `eus` channel group) at the same flat $0.25/hour HCP rate with zero extended-support surcharge.
2. **Compute Management Fees & Support Plan Ownership:** Amazon EKS Auto Mode adds a per-instance compute management fee for automated node provisioning and patching, and AWS Support plans (such as tiered AWS Enterprise Support) are billed separately. ROSA bundles **Red Hat Premium Support** directly inside the OpenShift service fee, while underlying EC2 instances in a ROSA account remain subject to AWS Support if the account carries that plan.
3. **Integrated Platform vs. DIY CNCF Assembly:** EKS Auto Mode genuinely simplifies node operations and core Kubernetes add-ons, yet enterprises still assemble, secure, upgrade, and operate their own Internal Developer Platform (GitOps, enterprise registry, integrated monitoring and alerting, SCC-equivalent admission guardrails, and hybrid parity with on-premises clusters). ROSA HCP ships that integrated platform out of the box using the exact same OpenShift operating model teams run on bare metal.

![AWS Kubernetes Decision Framework: EKS Auto Mode vs. ROSA HCP](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/01-h1-3yr-tco-eks-vs-rosa-hcp.png?v=3)

*Figure 2: Structural AWS Kubernetes decision framework separating verified public control-plane, lifecycle, and non-app node mechanics (Panel A) from the five contract- and team-dependent cost dimensions to model directly with your AWS and Red Hat account teams (Panel B).*

### Worked Two-Layer Cost Reality: Raw AWS Fees vs. Fully-Loaded Fleet TCO

To keep the Month-15 claim auditable rather than hand-waved, here is the exact arithmetic at public us-east-1 On-Demand list rates (excluding identical underlying EC2 instance spend, which both platforms pay equally):

| Cost Layer (us-east-1 On-Demand List Rates, Month 15+) | Amazon EKS Auto Mode (Extended Support) | ROSA HCP (24-Mo EUS Term 1) | Honest Verdict |
| :--- | :---: | :---: | :--- |
| **Raw Service Fees — 2× m5.xlarge Cluster** | **$438/mo** CP (`$0.60/hr`) + ~$33 Auto Mode fee = **~$471/mo** | **$182.50/mo** CP (`$0.25/hr`) + **$249.66/mo** ROSA fee (8 vCPU) = **$432/mo** | Virtual parity on a 2-worker cluster once EKS hits Month 15. |
| **Raw Service Fees — 3× m5.xlarge Cluster** | **$438/mo** CP + ~$50 Auto Mode fee = **~$488/mo** | **$182.50/mo** CP + **$374.49/mo** ROSA fee (12 vCPU) = **$557/mo** | **EKS still wins on raw AWS bill** (~$69–$119/mo lower per 3-node cluster before ROSA 1Y/3Y Private Offers). |
| **10-Cluster Regulated Estate (3× m5.xlarge each, Annualized)** | **~$58.6K/yr** raw fees + external CloudWatch/AMP/ECR + **0.5–1.0 DIY platform FTE** (`~$80K–$180K/yr`) = **~$140K–$240K+/yr** | **~$66.8K/yr** On-Demand raw fees (lower with 1Y/3Y Private Offer) with integrated IDP & bundled Red Hat Premium Support | **Staffing & DIY platform assembly drive the crossover:** the ~$8K–$14K/yr raw fee gap is outweighed 5×–10× by even half a dedicated FTE building and maintaining a separate CNCF IDP. |

### Five Dimensions to Plug Into Your Own Quote (Without Guessing Drifting Rates)

| Evaluation Dimension | What to Compare Apples-to-Apples | Why Skipping It Distorts the Decision |
| :--- | :--- | :--- |
| **1. Equal EC2 & Service Commitments** | Apply matching 1- or 3-year EC2 Savings Plans / Reserved Instances to **both** EKS Auto Mode and ROSA HCP, alongside ROSA Private Offer commitments and AWS EDP/MAP terms. | Comparing committed ROSA against On-Demand EKS (or ignoring ROSA multi-year Private Offers) skews raw compute comparisons dramatically. |
| **2. Support Plan Attribution** | Verify how tiered AWS Enterprise Support applies to underlying EC2 nodes on **both** platforms (ROSA Marketplace software fees are excluded), contrasted against Red Hat Premium Support bundled into ROSA. | Large AWS estates step down across Enterprise Support tiers, while small AWS-only accounts may not carry Enterprise Support at all. |
| **3. Upgrade Cadence & Change Freezes** | Measure how often regulated production clusters realistically miss EKS's 14-month standard window versus ROSA HCP's 24-month EUS Term 1 window. | Across 10–20+ regulated clusters, hitting EKS's 6× Extended Support cliff repeatedly turns the lowest sticker price into a steep recurring surcharge. |
| **4. Platform RAM, Metered Add-Ons, & FTEs** | Weigh ROSA HCP's ~8 GiB of worker RAM used by built-in Ingress, Monitoring, and Registry against EKS's separately metered AWS add-ons (CloudWatch, AMP, ECR), shared-VPC NAT/egress design (Part 02), and internal platform FTE capacity. | Raw cluster-fee comparisons ignore both external AWS observability bills and the engineering headcount needed to sustain a DIY CNCF IDP. |
| **5. Guest OS & VM Licensing Scope** | For cloud VMs on ROSA bare-metal pools versus AWS MGN + EC2, validate dedicated host vs. shared-pool rules (Windows Server, SQL Server, and RHEL guest entitlements) via a complimentary AWS OLA and vendor reps. | Guest OS and database licensing rules often outweigh hypervisor or control-plane fees on VM-heavy migrations. |

Two crisp, durable recommendations follow directly from those structural mechanics:

- **Where Amazon EKS Auto Mode wins:** If an organization runs **1 to 3 AWS-only clusters**, has zero on-premises OpenShift footprint, already employs an experienced CNCF platform engineering team, and upgrades cleanly inside every 14-month window, **EKS Auto Mode wins cleanly on raw cloud bill** — especially with EC2 Savings Plans applied — with zero platform subscription.
- **Where ROSA HCP wins decisively:** Once an enterprise operates **5+ regulated clusters** (dev, UAT, prod, DR, AI) whose change windows risk EKS's 6× Month-15 cliff, wants an integrated enterprise platform with bundled Red Hat Premium Support rather than staffing DIY CNCF assembly, **or** already runs **on-premises OpenShift** and wants one consistent hybrid control plane (RHACM and Argo CD) from bare metal to AWS, **ROSA HCP delivers the cleaner architectural and total-cost outcome**.

---

## 4. Designing Our Day-1 ROSA HCP 4.22.25 Baseline (and Why Every Decision Matters)

Translating bare-metal OpenShift habits into AWS becomes straightforward once we map every physical datacenter dependency onto its AWS native equivalent:

| On-Premises Bare-Metal Prerequisite | AWS ROSA HCP Equivalent | Verified Live on `rosa-h1` |
| :--- | :--- | :--- |
| Corporate VLANs, Routing, & Split DNS | Bring-Your-Own VPC (10.0.0.0/16) + Route 53 | 3-AZ VPC (10.0.10–12.0/24 priv, 10.0.1–3.0/24 pub) |
| External HAProxy / F5 L4 VIPs | AWS Network Load Balancer (NLB) | `router-default` AWS NLB (`LoadBalancer`) |
| LVM Storage (LVMS) / OpenShift Data Foundation (ODF) | AWS EBS CSI (`gp3-csi`) & Amazon EFS | `gp3-csi` default (`WaitForFirstConsumer`, expandable) |
| Static Cloud Credentials / Service Users | AWS STS + Managed OIDC + Account/Operator Roles | `ManagedOpenShift-HCP-ROSA-*` + Managed OIDC |
| Local `oc` / `openshift-install` | AWS Marketplace ROSA link + ROSA CLI 1.2.68+ | ROSA CLI 1.2.68 + OC 4.20.46 + Terraform 1.17.3 |

### Four Deliberate Day-1 Architectural Choices

1. **Why OpenShift 4.22.25 Instead of 4.20 or Newly Listed 5.0.5?**
   Running `rosa list versions --hosted-cp` in late December 2026 shows **4.22.25** as the official default Hosted Control Plane release right beneath newly listed 5.0.5. We chose **4.22.25** deliberately: OpenShift 4.22 is the **official minimum release for Red Hat build of Karpenter (AutoNode)**, which we prove live later in this series, carries even-release EUS longevity, and provides a supported **in-place upgrade path to OpenShift 5.0** once organizations validate optional Day-2 operators.
2. **Why 2 Workers Across 2 AZs Inside a 3-AZ VPC?**
   Unlike ROSA Classic's rigid 1-AZ or 3-AZ binary, ROSA HCP is subnet-driven: `rosa create cluster --hosted-cp` requires `--replicas` to be a multiple of the number of private subnets passed. Because **etcd quorum already runs across 3 AZs inside Red Hat's Hosted Control Plane**, passing 2 private + 2 public subnets (us-east-1a and us-east-1b) with `--replicas 2` deploys **1 worker per AZ** — proving HCP's 2-worker cost floor while still surviving a single-AZ failure at $0 extra compute spend.
   *Production capacity caveat:* A 2-AZ worker pool requires 100% failover headroom (2N) if one AZ drops, whereas a 3-AZ pool requires only +50% headroom (N+1) and supports 3-way quorum for stateful in-cluster operators. Our Terraform VPC therefore pre-provisions all 3 AZs (us-east-1a, 1b, and 1c) with 3 per-AZ NAT Gateways (`single_nat_gateway = false`; teams running 24/7 Dev VPCs can flip that boolean to `true` to reduce fixed hourly NAT Gateway charges, while large multi-cluster estates typically centralize egress NAT and firewall inspection in a shared VPC as we build in Part 02) so scaling to full 3-AZ production requires zero VPC rework.
3. **Why Decouple Terraform (VPC) From `rosa` CLI (Cluster Lifecycle)?**
   For large multi-cluster AWS estates, Red Hat's Managed OpenShift Black Belt team maintains the Apache-2.0 `rh-mobb/validated-pattern-terraform-rosa` repository built on the Red Hat Cloud Services (RHCS) Terraform provider. For our series, we keep **Terraform strictly on AWS networking, IAM, and KMS** and **`rosa` CLI on cluster lifecycle** — mirroring real enterprise NetOps vs. PlatformOps ownership cleanly and avoiding provider state-drift overhead during rapid lab iteration.
4. **Why Bake Subnet Discovery and FinOps Tags Into Terraform From Day 1?**
   Without explicit AWS load-balancer discovery tags, the Ingress Operator leaves AWS Network Load Balancers stuck in Pending because it cannot tell which subnets accept internal versus internet-facing traffic. Tagging every private subnet with `kubernetes.io/role/internal-elb = "1"` and every public subnet with `kubernetes.io/role/elb = "1"` — alongside uniform FinOps tags (`Project=track-h-rosa`, `Lab=h1`, `AutoTeardown=true`) — prevents Day-1 Ingress stalls and lets automated AWS sweeps verify $0.00/hour after every lab teardown.

Here is the core 3-AZ Terraform VPC subnet and tagging block (key excerpt; full turnkey modules stay in our private IaC vault):

```hcl
resource "aws_subnet" "public" {
  count                   = var.create_public_subnets ? length(var.azs) : 0
  vpc_id                  = aws_vpc.this.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, 1 + count.index) # 10.0.1-3.0/24
  availability_zone       = var.azs[count.index]
  map_public_ip_on_launch = false
  tags = {
    Name                     = "${var.name_prefix}-pub-${var.azs[count.index]}"
    "kubernetes.io/role/elb" = "1"
  }
}

resource "aws_subnet" "private" {
  count             = length(var.azs)
  vpc_id            = aws_vpc.this.id
  cidr_block        = cidrsubnet(var.vpc_cidr, 8, 10 + count.index) # 10.0.10-12.0/24
  availability_zone = var.azs[count.index]
  tags = {
    Name                              = "${var.name_prefix}-priv-${var.azs[count.index]}"
    "kubernetes.io/role/internal-elb" = "1"
  }
}
```

And the exact non-interactive `rosa create cluster` baseline command (note that `--tags` uses `Key:Value` colon syntax in the ROSA CLI, unlike Terraform's `Key=Value`):

```bash
rosa create cluster \
  --cluster-name rosa-h1 --hosted-cp --sts --mode auto \
  --region us-east-1 --version 4.22.25 \
  --compute-machine-type m5.xlarge --replicas 2 \
  --subnet-ids "${PRIV_AZ_A},${PRIV_AZ_B},${PUB_AZ_A},${PUB_AZ_B}" \
  --machine-cidr 10.0.0.0/16 --pod-cidr 10.128.0.0/14 \
  --service-cidr 172.30.0.0/16 --host-prefix 23 \
  --oidc-config-id "${OIDC_ID}" --operator-roles-prefix rosa-h1 \
  --billing-account "${AWS_ACCOUNT_ID}" \
  --tags "Project:track-h-rosa,Lab:h1,AutoTeardown:true" --yes
```

---

## 5. Three Real Late-2026 Live Field Scars (Install Through Teardown)

Running a fresh build and teardown in December 2026 exposed three subtle traps that older 2024–2025 ROSA tutorials never mention:

1. **Red Hat KB 7137057 — Mandatory `ocm-role` Enforcement (Effective November 1, 2026):**
   Previously, CLI-only `rosa create cluster` installs worked as soon as HCP Account Roles, Managed OIDC, and Operator Roles existed. Red Hat rolled out gradual enforcement on October 1, 2026 and made a linked **OpenShift Cluster Manager (OCM)** Role **strictly mandatory for all ROSA customers on November 1, 2026**. Our very first cluster create attempt failed immediately with `CLUSTERS-MGMT-400: Organization '...' is not authorized to access AWS Account '...'`. Running two $0 one-time commands (`rosa create ocm-role --admin --mode auto --yes` and `rosa create user-role --mode auto --yes`) cleared the gate cleanly.
2. **Stale Legacy `rosa` CLI Mirror Path:**
   Red Hat's older `/pub/openshift-v4/clients/rosa/latest/rosa-linux.tar.gz` mirror stopped updating at version 1.2.53 (failing version checks). Pulling from Red Hat's current Content Gateway path (`/pub/cgw/rosa/latest/rosa-linux.tar.gz`) delivers ROSA CLI 1.2.68 cleanly with zero warning banners.
3. **Orphaned `<cluster-id>-vpce-private-router` Security Group Blocking VPC Teardown:**
   After `rosa delete cluster` completed, ROSA HCP left behind an out-of-band `<cluster-id>-vpce-private-router` Security Group prefixed with the internal OCM cluster ID rather than the cluster name, causing `terraform destroy` on the VPC to hang past 9 minutes before failing with `DependencyViolation`. Sweeping remaining non-default Security Groups scoped to the target VPC ID via `aws ec2 delete-security-group` right before `terraform destroy` lets the VPC delete cleanly in seconds.

---

## 6. Live AWS Proof: 4-Stage Stopwatch, 2 Multi-AZ Workers, & Day-1 GA Workload Check

### Honest 4-Stage Provisioning Stopwatch

A common marketing shortcut is quoting only the moment OCM flips `state=ready`, even though worker nodes and platform operators still take several minutes to join and converge. Here is the exact 4-stage wall-clock timeline recorded from our live us-east-1 build:

| Provisioning Milestone | Elapsed Wall-Clock | Live Verification Signal |
| :--- | :---: | :--- |
| **1. Hosted Control Plane ready** | **12m 59s** | `rosa describe cluster` flipped `installing -> ready` (0 workers joined yet) |
| **2. Both Multi-AZ Workers Ready** | **15m 48s** | `oc get nodes` showed m5.xlarge ready in us-east-1a (15m 45s) & us-east-1b (15m 48s; +2m 49s after CP Ready) |
| **3. Web Console, Ingress NLB, & DNS** | **17m 30s** | `console`, `ingress`, and `dns` ClusterOperators Available |
| **4. All 22/22 ClusterOperators Ready** | **20m 59s** | `monitoring` finished converging (22/22 Available, 0 Degraded) |

![Live ROSA HCP 4.22.25 Baseline Describe and 12m 59s Stopwatch](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/02-h1-live-rosa-hcp-describe-stopwatch.png?v=2)

*Figure 3: Live `rosa describe cluster` summary proving Hosted Control Plane enabled, OpenShift 4.22.25, Multi-AZ (us-east-1a and us-east-1b), standard 10.0.0.0/16, 10.128.0.0/14, and 172.30.0.0/16 CIDRs, AWS STS enabled, and 12m 59s Control Plane ready time.*

![Live ROSA HCP Nodes Across 2 AZs and 22/22 ClusterOperators Available](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/03-h1-live-zero-master-infra-nodes.png?v=2)

*Figure 4: Live `oc get nodes` and `rosa list machinepools` confirming two m5.xlarge worker pools (`workers-0` in us-east-1a, `workers-1` in us-east-1b), zero master or infra nodes, and 22/22 ClusterOperators available.*

![Live AWS EC2 Console Showing Only 2 Running Worker Instances](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/04-h1-live-aws-ec2-two-workers-only.png?v=2)

*Figure 5: Live AWS EC2 Console (us-east-1) visually confirming that only 2 m5.xlarge worker instances bill in our AWS account (account ID masked to 123456789012), compared with ROSA Classic's 7–9 node floor.*

![Live OpenShift Web Console Overview on ROSA HCP 4.22.25](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/05a-h1-live-ocp-overview-hcp-healthy.png?v=2)

*Figure 6: Live OpenShift Web Console (Home -> Overview) confirming Red Hat OpenShift Service on AWS, OpenShift 4.22.25, bundled SLA: Premium, and green Cluster, Dynamic Plugins, Operators, and Insights status. Both visible Day-0 amber warnings are expected immediately post-install: `AlertmanagerReceiversNotConfigured` clears once notification receivers are wired, and `TargetDown` reflects the transient `control-plane-metrics-forwarder` bootstrap scrape window (4 early pod restarts while all 22/22 ClusterOperators report Available with 0 Degraded).*

### Upfront Day-1 Workload Reality Check: OpenShift AI vs. OpenShift Virtualization on ROSA HCP

Before committing an enterprise roadmap to ROSA HCP, architects always ask two Day-1 workload questions: are **Red Hat OpenShift AI (RHOAI)** and **OpenShift Virtualization** both genuinely available out of the box — and do both make economic sense in AWS?

The Software Catalog on our fresh `rosa-h1` cluster confirms both are first-class Red Hat offerings:

![Live OpenShift Software Catalog Showing Red Hat OpenShift AI GA Tile](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/05b-h1-live-ocp-operatorhub-rhoai-ga.png?v=2)

*Figure 7: Live Software Catalog on `rosa-h1` confirming official Red Hat OpenShift AI availability — the foundation for our upcoming elastic GPU inference lab.*

![Live OpenShift Software Catalog Showing OpenShift Virtualization and MTV GA Tiles](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/05c-h1-live-ocp-operatorhub-virt-mtv-ga.png?v=2)

*Figure 8: Live Software Catalog on `rosa-h1` confirming official OpenShift Virtualization and Migration Toolkit for Virtualization (MTV) operators.*

Yet technical availability and CFO economics are two separate questions:

- **Elastic Enterprise AI (Strong Cloud Win):** Pairing Red Hat OpenShift AI (RHOAI) with **Kubernetes Event-driven Autoscaling (KEDA)** inference-queue triggers and Karpenter GPU nodes (g6 and g5 families) unlocks genuine pay-for-what-you-use GPU elasticity that on-premises bare metal cannot replicate without over-buying hardware — a workflow we test end-to-end later in this series.
- **OpenShift Virtualization on AWS — Networking, Identity, & Licensing Dimensions (re:Invent 2026):** Moving legacy VMs onto cloud OpenShift historically hit three operational hurdles: re-IPing hardcoded apps, maintaining custom VM credential vaults, and navigating bare-metal guest licensing. In December 2026, Red Hat and AWS narrowed those gaps meaningfully. **Direct VM BGP routing** (via the Red Hat BGP Cloud Connector Operator peering with AWS VPC Route Server) keeps fixed VM IPs intact with automatic failover **when an entire subnet prefix (such as a `/24`) swings cleanly into AWS** — whereas during **partial-subnet coexistence** (splitting one `/24` simultaneously across on-premises and AWS), teams should still evaluate cloud-native re-IPing, full-VLAN wave swings, or dedicated L2-extension coexistence patterns rather than advertising overlapping prefixes. **AWS STS cloud identity via `virtiofs`** removes static-key rotation toil for VMs. On licensing, **AWS-billed Windows License Included machine pools** simplify Microsoft BYOL and Dedicated Host compliance overhead — though billing still applies across the full host vCPU capacity of that pool, so Red Hat recommends isolating Windows VMs onto dedicated Windows pools (and validating exact Windows, SQL Server, and RHEL guest licensing via a complimentary **AWS OLA** and vendor account teams).
- **OpenShift Virtualization on AWS — The Bare-Metal Compute Floor:** What those networking and identity improvements do not change is the underlying physical sizing constraint: OpenShift Virtualization on ROSA HCP requires **bare-metal EC2 worker nodes** (a minimum of 2 `.metal` hosts for HA, such as 2× m6i.metal = 256 vCPUs). For small and mid-size VMware-to-AWS lift-and-shifts that cannot fill two full bare-metal hosts, **AWS Application Migration Service (MGN) onto right-sized EC2** still delivers cleaner unit economics. OpenShift Virtualization pays off best for large, high-density estates that amortize that 2-node bare-metal floor across one unified VM-and-container platform on AWS, or for on-premises VMware exits where physical hardware is already owned.

---

## 7. Whiteboard Mental Model & Day-1 Baseline Summary

The mental model we keep on the whiteboard whenever an executive asks whether managed OpenShift on AWS pays for itself is **The 3-Layer Cloud Kubernetes Iceberg**: sticker control-plane pricing ($0.10 vs. $0.25/hr) sits above the waterline, while the real 3-year cost lives underneath in **Layer 2 (non-app VMs plus EKS's 6× Month-15 Extended Support cliff)** and **Layer 3 (DIY platform integration FTEs plus hybrid operational drift)**.

### 5-Point ROSA HCP Day-1 Baseline Summary

1. **One-time OCM authorization per account (Red Hat KB 7137057):** Linking `ocm-role` and `user-role` alongside HCP Account Roles and Managed OIDC clears the November 1, 2026 onboarding gate before Cluster #1 launches.
2. **OpenShift 4.22.25 as the Day-1 floor:** Starting on the official 4.22 default guarantees Red Hat build of Karpenter (AutoNode) eligibility, even-release EUS stability, and a clean in-place upgrade path to OpenShift 5.0.
3. **Production-shaped 3-AZ 10.0.0.0/16 VPC from Day 1:** Tagging private subnets with `kubernetes.io/role/internal-elb=1` and public subnets with `kubernetes.io/role/elb=1` — while spreading even a 2-worker minimum across 2 AZs (1 worker per AZ) — eliminates single-AZ awkwardness and prepares cleanly for 3-AZ production scaling.
4. **Two-stage convergence expectations:** Tracking both Control Plane Ready (~13 minutes) and full 22/22 ClusterOperator convergence (~20–21 minutes) sets honest expectations for automation pipelines and stakeholders.
5. **Public API scoped strictly to evaluation:** We keep public-API baselines out of regulated production, locking both API and Ingress to private-only (`--private --default-ingress-private`) behind inspected egress (Transit Gateway Appliance Mode + AWS Network Firewall), a separate Ingress DMZ VPC over PrivateLink, and live-rotated customer-managed KMS keys next.

What drove your organization's platform decision between Amazon EKS Auto Mode and Managed OpenShift on AWS — fleet scale, compliance upgrade windows, or hybrid consistency with on-premises teams?

---

*Series Navigation: **Part 01 (You Are Here)** · [Part 02: Private ROSA HCP Inside an AWS SRA Multi-Account Perimeter →](https://dev.to/michlin0825/the-only-version-regulated-enterprises-accept-private-rosa-hcp-inside-an-aws-sra-multi-account-3pkk)*

*Full Retina Edition & IaC Note: Read the [Full Retina Edition on GitHub Pages](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h1-rosa-hcp-day1-baseline-tco/) to zoom any diagram or terminal capture cleanly. Key Terraform VPC and `rosa` CLI configurations are shown inline above; full turnkey Track H automation bundles stay private for live peer and hiring-manager walkthroughs on request, while our permanent open-source declarative IaC showcase remains available in [manifests/lab-a1 through lab-a5](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests).*
