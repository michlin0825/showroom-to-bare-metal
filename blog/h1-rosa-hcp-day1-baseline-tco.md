---
title: "From Bare Metal to Managed Cloud Without Starting Over: Designing Your ROSA HCP Baseline"
published: true
description: "Why a $0.10/hr EKS control plane rarely tells the full enterprise story — building a live Multi-AZ AWS ROSA HCP 4.22.25 baseline (12m 59s control plane ready, 2 workers across 2 AZs, 0 master or infra VMs, ~75% allocatable CPU request headroom and ~73.5% RAM free), exposing late-2026 onboarding scars (KB 7137057), and modeling Amazon EKS Auto Mode vs. ROSA HCP."
tags: aws, kubernetes, openshift, devops
series: "AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/h1-cover.png?v=3
---

A $0.10 per hour Amazon EKS control plane looks 60% cheaper than managed OpenShift on a slide deck. Once that comparison stretches past Month 15 across a regulated enterprise fleet, non-application virtual machines, a 6× Extended Support jump, and DIY platform engineering headcount shift the total-cost equation sharply — even where raw AWS bills stay close.

In this field walkthrough, we stood up a repeatable **Red Hat OpenShift Service on AWS with Hosted Control Planes (ROSA HCP)** Day-1 baseline on OpenShift 4.22.25 inside a 3-AZ AWS VPC. Our live build hit Control Plane Ready in **12m 59s** (both Multi-AZ workers ready at **15m 48s**, and all 22 cluster operators converged by **20m 59s**) with **only 2 workers across 2 AZs** and **0 master or infra VMs**. Even after Ingress, Monitoring, and Image Registry packed onto those workers, the cluster retained **~75% allocatable CPU request headroom** and **~73.5% free RAM** for application workloads.

*(Part 01 of our "AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet" series — written to stand completely on its own, moving from on-premises bare-metal discipline into AWS without abandoning a unified OpenShift operating model.)*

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

![ROSA Classic vs. ROSA HCP Day-1 Baseline Architecture](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/00-h1-rosa-hcp-baseline-arch.png?v=3)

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
| **OpenShift Worker Service Model** | Per-4-vCPU worker billing (Red Hat Premium Support bundled) | Per-4-vCPU worker billing (On-Demand or public 1Y/3Y contracts; Red Hat Premium Support bundled) |
| **Typical Control Plane Provisioning** | ~35–45 minutes | **12m 59s measured live** (20m 59s all 22 operators converged) |

### The Honest Trade-Off: Measuring Platform Pod Overhead on Workers

Removing dedicated Infra nodes is not free magic — those platform pods still consume CPU and memory on the worker pool. Before tearing down our live cluster, we ran `oc adm top nodes` and verified pod placement across `openshift-ingress`, `openshift-monitoring`, and `openshift-image-registry` on our 2× m5.xlarge (4 vCPU / 16 GiB each) baseline:

| Live Worker Node | Availability Zone | HA Platform Pods Confirmed Running | Idle CPU Used | Idle Memory Used | Free Headroom for Apps |
| :--- | :--- | :--- | :---: | :---: | :---: |
| `ip-10-0-10-163.ec2.internal` | us-east-1a | `router-default`, `image-registry`, `prometheus-k8s-1`, `alertmanager-main-1` | **264m (7%)** | **4,050 MiB (27%)** | **~93% CPU / ~73% RAM** |
| `ip-10-0-11-28.ec2.internal` | us-east-1b | `router-default`, `image-registry`, `prometheus-k8s-0`, `alertmanager-main-0`, `thanos-querier` | **202m (5%)** | **3,879 MiB (26%)** | **~95% CPU / ~74% RAM** |

Total Day-0 live utilization across both workers combined came to **466m CPU (~6%) and 7.74 GiB RAM (~26.5%)**, leaving **~94% live idle CPU and ~73.5% RAM** unused under `oc adm top nodes`.

**Scheduler Requests vs. Live Utilization:** Live `top` utilization is not the same as Kubernetes scheduler CPU requests. On a 4-vCPU m5.xlarge worker, RHCOS kubelet reservations plus OpenShift DaemonSets and platform pod requests claim roughly **1 of 4 vCPUs (~25%)**, leaving **~75% allocatable CPU request headroom** for application pods — the exact per-node allocatable tax we measure live during our 50-pod burst in Part 03.

For small and mid-size clusters, trading ~7.7 GiB of worker RAM and ~1 vCPU of request headroom to eliminate 5 to 6 dedicated Master and Infra EC2 VMs per cluster is an easy win. Only on very high-ingress or heavy user-workload-monitoring production clusters do teams still add a dedicated tainted workload pool to isolate router and Prometheus bursts cleanly.

---

## 3. Structural Cost & Decision Framework: EKS Auto Mode vs. ROSA HCP

When CFOs and VP Infrastructure leaders evaluate AWS Kubernetes, comparing $0.10/hour (EKS) against $0.25/hour (ROSA HCP) misses three structural mechanics that shape multi-year economics far more than the headline control-plane rate — and pinning speculative 3-year dollar totals quickly drifts with regional rates, private offers, and local salaries. Instead, we separate **verified structural facts** from the **customer-specific dimensions** every team must model with its account team:

1. **The 6× EKS Extended Support Cliff:** Amazon EKS standard Kubernetes support runs **14 months** at **$0.10/hour** (~$73/month). Regulated enterprise clusters that fall past Month 14 automatically enter Extended Support at **$0.60/hour** (~$438/month per cluster — a **6× increase**). By contrast, even-numbered OpenShift releases on ROSA HCP provide **up to 24 months of lifecycle support** (18 months standard plus 6 months of Extended Update Support Term 1 via the `eus` channel group) at the same flat $0.25/hour HCP rate with zero extended-support surcharge.
2. **Compute Management Fees & Support Plan Ownership:** Amazon EKS Auto Mode adds a per-instance compute management fee for automated node provisioning and patching, and AWS Support plans (such as tiered AWS Enterprise Support) are billed separately. ROSA bundles **Red Hat Premium Support** directly inside the OpenShift service fee, while underlying EC2 instances in a ROSA account remain subject to AWS Support if the account carries that plan.
3. **Integrated Platform vs. DIY CNCF Assembly:** EKS Auto Mode genuinely simplifies node operations and core Kubernetes add-ons, yet enterprises still assemble, secure, upgrade, and operate their own Internal Developer Platform (GitOps, enterprise registry, integrated monitoring and alerting, SCC-equivalent admission guardrails, and hybrid parity with on-premises clusters). ROSA HCP ships that integrated platform out of the box using the exact same OpenShift operating model teams run on bare metal.

![AWS Kubernetes Decision Framework: EKS Auto Mode vs. ROSA HCP](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/01-h1-3yr-tco-eks-vs-rosa-hcp.png?v=4)

*Figure 2: Structural AWS Kubernetes decision framework separating verified public control-plane, lifecycle, and non-app node mechanics (Panel A) from the five contract- and team-dependent cost dimensions to model directly with your AWS and Red Hat account teams (Panel B).*

### Worked Two-Layer Cost Reality: Raw AWS Fees vs. Fully-Loaded Fleet TCO

To keep the economics auditable without guessing opaque contracts, the worked model below uses **publicly published us-east-1 list pricing verified December 2026** (at 730 hours/month) against [AWS EKS Pricing](https://aws.amazon.com/eks/pricing/) ($0.10/hr Standard, $0.60/hr Extended, ~$0.023/hr Auto Mode per m5.xlarge at ~12% of $0.192/hr) and [AWS ROSA Pricing](https://aws.amazon.com/rosa/pricing/) ($0.25/hr HCP plus per-4-vCPU list rates: $0.171/hr On-Demand, $1,000/yr 1-Year, and $667/yr 3-Year).

> **Scope & Modeling Assumptions (Not a Project Quote):**
> - **Equal AWS infra & optional AWS Support excluded:** Identical underlying EC2/EBS compute and any account-level AWS Support plan are excluded equally from both columns. Neither EKS Auto Mode nor ROSA requires an Outposts-style mandatory Enterprise Support contract to deploy, though AWS requires Developer Support or higher to open ROSA cases via AWS Support Center. Amazon EKS bundles no technical support (and AWS Support excludes DIY third-party CNCF add-ons), whereas ROSA HCP bundles **24×7 Red Hat Premium Support + SRE** inside its service fee — and ROSA AWS Marketplace software fees are excluded from AWS Support's monthly % calculation per [AWS Support Pricing](https://aws.amazon.com/premiumsupport/pricing/).
> - **Public list pricing only:** Private negotiated AWS EDP discounts, custom Marketplace Private Offers, and time-bound migration funding or incentive programs (such as AWS MAP credits) are intentionally excluded because eligibility and terms vary per account. Those programs can shift final project invoices at evaluation time, while the directional logic of this two-layer model stays intact.
> - **Illustrative estimate only:** Staffing (0.5–1.0 DIY FTE at $80K–$180K/yr) is a parameterized assumption, never a direct project quote — each organization plugs its own regional invoices, AWS Support tier, and contracted terms into the same two-layer model.

| 3× m5.xlarge Scenario (Public List) | EKS Auto Mode (List) | ROSA HCP (Public List) |
| :--- | :--- | :--- |
| **Months 1–14** *(EKS Standard)* | **~$123/mo**<br>$73 CP + ~$50 Auto Mode | **$557/mo** On-Demand<br>**$433/mo** (1-Yr) · **$349/mo** (3-Yr) |
| **Month 15+** *(EKS Extended)* | **~$488/mo**<br>$438 CP + ~$50 Auto Mode | **$557/mo** On-Demand<br>**$433/mo** (1-Yr) · **$349/mo** (3-Yr) |
| **10× Fleet / yr** *(Raw, M15+)* | **~$58.6K/yr**<br>+ metered CloudWatch/AMP/ECR | **$66.8K/yr** On-Demand<br>**$51.9K/yr** (1-Yr) · **$41.9K/yr** (3-Yr) |
| **10× Fleet + Staffing** *(Illustrative)* | **~$139K–$239K+/yr**<br>+ 0.5–1.0 DIY FTE ($80K–$180K) | **$41.9K–$66.8K/yr** list<br>integrated IDP + Red Hat Support |

Three FinOps realities follow straight from those public list curves:

- **Months 1–14 and large dense clusters favor EKS on raw fees:** When teams upgrade reliably inside 14 months (~$123/mo vs. $349–$557/mo on 3 workers) or run large 20-node clusters — where EKS's control plane stays flat while ROSA's per-4-vCPU fee scales linearly — Amazon EKS wins cleanly on raw cloud software fees.
- **Month 15+ flips under public 1-Yr and 3-Yr ROSA list contracts:** Across regulated 3-node clusters that miss EKS's 14-month window, EKS Auto Mode jumps to ~$488/mo ($438/mo on Standard EKS without Auto Mode) — narrowing to ~$69/mo below ROSA On-Demand ($557/mo) and costing **more** than AWS's publicly published 1-Year ($433/mo) and 3-Year ($349/mo) ROSA contracts.
- **Layer 2 staffing usually outweighs Layer 1 either way:** Parameterizing even **0.5–1.0 DIY platform FTE ($80K–$180K/yr)** plus separately metered CloudWatch/AMP/ECR puts a 10-cluster EKS fleet at **~$139K–$239K+/yr** at Month 15+ (and **~$95K–$195K+/yr** even during Months 1–14) — proving **upgrade cadence, cluster topology, and engineering bandwidth** drive the FinOps call far more than the $0.10 vs. $0.25 sticker price.

### Five-Point CFO & Procurement Quote Checklist

Before locking a multi-year quote with AWS and Red Hat account teams, we normalize five variables that routinely skew side-by-side spreadsheets:

- **1. Equal EC2 & Service Commitments:** We apply matching 1- or 3-year EC2 Savings Plans or Reserved Instances to **both** platforms alongside AWS's published 1-Year or 3-Year ROSA list contracts, rather than comparing committed ROSA against On-Demand EKS (leaving private EDP, Marketplace, or migration-incentive terms to customer-specific account quotes).
- **2. Support Plan Attribution:** We check how tiered AWS Enterprise Support applies to underlying EC2 nodes on **both** platforms (ROSA Marketplace software fees are excluded), contrasted against Red Hat Premium Support bundled into ROSA.
- **3. Upgrade Cadence & Change Freezes:** We measure how often regulated clusters realistically cross EKS's 14-month standard window versus ROSA HCP's 24-month EUS Term 1 window, where EKS's 6× surcharge compounds quickly across 10–20+ clusters.
- **4. Platform RAM, Metered Add-Ons, & FTEs:** We weigh ROSA HCP's ~8 GiB of shared worker RAM for built-in Ingress, Monitoring, and Registry against EKS's metered AWS add-ons (CloudWatch, AMP, ECR), shared-VPC egress (Part 02), and DIY platform FTEs.
- **5. Guest OS & VM Licensing Scope:** For cloud VMs on ROSA bare-metal pools versus AWS MGN + EC2, we validate dedicated-host versus shared-pool rules (Windows Server, SQL Server, and RHEL entitlements) through a complimentary AWS OLA.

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

A common marketing shortcut is quoting only the moment OCM flips `state=ready`, even though worker nodes and platform operators still take several minutes to join and converge. Here is the exact 4-stage wall-clock timeline recorded from our single live us-east-1 build:

| Provisioning Milestone | Elapsed Wall-Clock | Live Verification Signal |
| :--- | :---: | :--- |
| **1. Hosted Control Plane ready** | **12m 59s** | `rosa describe cluster` flipped `installing -> ready` (0 workers joined yet) |
| **2. Both Multi-AZ Workers Ready** | **15m 48s** | `oc get nodes` showed m5.xlarge ready in us-east-1a (15m 45s) & us-east-1b (15m 48s; +2m 49s after CP Ready) |
| **3. Web Console, Ingress NLB, & DNS** | **17m 30s** | `console`, `ingress`, and `dns` ClusterOperators Available |
| **4. All 22/22 ClusterOperators Ready** | **20m 59s** | `monitoring` finished converging (22/22 Available, 0 Degraded) |

![Live ROSA HCP 4.22.25 Baseline Describe and 12m 59s Stopwatch](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/02-h1-live-rosa-hcp-describe-stopwatch.png?v=2)

*Figure 3: Live `rosa describe cluster` summary proving Hosted Control Plane enabled, OpenShift 4.22.25, Multi-AZ (us-east-1a and us-east-1b), standard 10.0.0.0/16, 10.128.0.0/14, and 172.30.0.0/16 CIDRs, AWS STS enabled, and 12m 59s Control Plane ready time.*

Inspecting Kubernetes nodes and operators directly confirmed zero master or infra VMs and all 22 cluster operators converged cleanly:

![Live ROSA HCP Nodes Across 2 AZs and 22/22 ClusterOperators Available](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/03-h1-live-zero-master-infra-nodes.png?v=3)

*Figure 4: Live `oc get nodes` and `rosa list machinepools` confirming two m5.xlarge worker pools (`workers-0` in us-east-1a, `workers-1` in us-east-1b), zero master or infra nodes, and 22/22 ClusterOperators available.*

Opening the AWS EC2 Console verified the exact billable footprint in our AWS account — just two worker instances instead of ROSA Classic's 7–9 node floor:

![Live AWS EC2 Console Showing Only 2 Running Worker Instances](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/04-h1-live-aws-ec2-two-workers-only.png?v=2)

*Figure 5: Live AWS EC2 Console (us-east-1) visually confirming that only 2 m5.xlarge worker instances bill in our AWS account (account ID masked to 123456789012), compared with ROSA Classic's 7–9 node floor.*

Finally, signing into the OpenShift Web Console confirmed bundled Red Hat Premium SLA status and overall Day-0 cluster health:

![Live OpenShift Web Console Overview on ROSA HCP 4.22.25](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/05a-h1-live-ocp-overview-hcp-healthy.png?v=2)

*Figure 6: Live OpenShift Web Console (Home -> Overview) confirming Red Hat OpenShift Service on AWS, OpenShift 4.22.25, bundled SLA: Premium, and green Cluster, Dynamic Plugins, Operators, and Insights status.*

**Day-0 Alert Note:** Both visible amber warnings are expected immediately after provisioning — `AlertmanagerReceiversNotConfigured` clears once notification receivers are wired, and `TargetDown` reflects the transient `control-plane-metrics-forwarder` bootstrap scrape window (4 early pod restarts while all 22/22 ClusterOperators report Available with 0 Degraded).

### Upfront Day-1 Workload Reality Check: OpenShift AI vs. OpenShift Virtualization on ROSA HCP

Before committing an enterprise roadmap to ROSA HCP, architects always ask two Day-1 workload questions: are **Red Hat OpenShift AI (RHOAI)** and **OpenShift Virtualization** both genuinely available out of the box — and do both make economic sense in AWS?

The Software Catalog on our fresh `rosa-h1` cluster confirms both are first-class Red Hat offerings, starting with Red Hat OpenShift AI:

![Live OpenShift Software Catalog Showing Red Hat OpenShift AI GA Tile](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/05b-h1-live-ocp-operatorhub-rhoai-ga.png?v=2)

*Figure 7: Live Software Catalog on `rosa-h1` confirming official Red Hat OpenShift AI availability — the foundation for our upcoming elastic GPU inference lab.*

Alongside AI, the catalog also ships OpenShift Virtualization and the Migration Toolkit for Virtualization (MTV) out of the box:

![Live OpenShift Software Catalog Showing OpenShift Virtualization and MTV GA Tiles](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h1/05c-h1-live-ocp-operatorhub-virt-mtv-ga.png?v=2)

*Figure 8: Live Software Catalog on `rosa-h1` confirming official OpenShift Virtualization and Migration Toolkit for Virtualization (MTV) operators.*

Yet technical availability and CFO economics are two separate questions:

- **Elastic Enterprise AI (Strong Cloud Win):** Pairing Red Hat OpenShift AI (RHOAI) with **Kubernetes Event-driven Autoscaling (KEDA)** inference-queue triggers and Karpenter GPU nodes (g6 and g5 families) unlocks genuine pay-for-what-you-use GPU elasticity that on-premises bare metal cannot replicate without over-buying hardware — a workflow we test end-to-end later in this series.
- **OpenShift Virtualization (High-Density .metal Estates Only):** Red Hat and AWS narrowed historical cloud-VM friction at re:Invent 2026 — adding Direct VM BGP routing for clean full-prefix subnet swings (while partial-subnet coexistence still favors re-IPing or dedicated L2-extension patterns), `virtiofs` AWS STS identity for VMs, and AWS-billed Windows License Included pools. Because those pools bill across full host vCPU capacity, guest licensing still merits validation via a complimentary **AWS OLA**. Even with those advances, OpenShift Virtualization on ROSA HCP requires a **2-host .metal HA floor** (for example, 2× m6i.metal = 256 vCPUs). For small and mid-size migrations to AWS, **AWS Application Migration Service (MGN)** on right-sized EC2 offers better unit economics. **OpenShift Virtualization** makes sense when a large VM fleet can fill two bare-metal AWS hosts, or when moving off VMware onto owned on-premises hardware.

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

**Series Navigation:** *Part 01 (You Are Here)* · **[Part 02: Private ROSA HCP Inside an AWS SRA Multi-Account Perimeter →](https://dev.to/michlin0825/the-only-version-regulated-enterprises-accept-private-rosa-hcp-inside-an-aws-sra-multi-account-3pkk)**

*Full Retina Edition & IaC Note: Read the [Full Retina Edition on GitHub Pages](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h1-rosa-hcp-day1-baseline-tco/) to zoom any diagram or terminal capture cleanly. Key Terraform VPC and `rosa` CLI configurations are shown inline above; full turnkey Track H automation bundles stay private for live peer and hiring-manager walkthroughs on request, while our permanent open-source declarative IaC showcase remains available in [manifests/lab-a1 through lab-a5](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests).*
