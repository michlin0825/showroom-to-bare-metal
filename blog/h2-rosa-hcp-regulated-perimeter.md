---
title: "The Only Version Regulated Enterprises Accept: Private ROSA HCP Inside an AWS SRA Multi-Account Perimeter"
published: true
description: "Hardening AWS ROSA HCP 4.22.25 into a banking-grade 4-account, 3-VPC AWS Security Reference Architecture perimeter with 0 public IPs in the workload account — live-verified Transit Gateway Appliance Mode + AWS Network Firewall inspected egress, PrivateLink DMZ dual-ingress (WAF 403 vs. reencrypt 200 and /32 SFTP/FIX E2E TLS), zero-downtime BYOK KMS v1-to-v2 rotation, and Amazon Cognito External OIDC on CLI and Web Console."
tags: aws, security, openshift, kubernetes
series: "AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/h2-cover.png
---

An AWS private subnet with a bare NAT Gateway will not pass a banking security review. Placing worker nodes on private IP addresses still leaves unconstrained outbound internet egress, shared administrative credentials, and internet-facing load balancers sitting inside the same AWS account that holds production workloads.

In this walkthrough, we harden **Red Hat OpenShift Service on AWS with Hosted Control Planes (ROSA HCP)** 4.22.25 across **4 AWS accounts** and **3 VPCs** aligned with the **AWS Security Reference Architecture (AWS SRA)** — leaving the workload account with **0 Internet Gateways, 0 NAT Gateways, 0 public load balancers, and 0 public IPs**. Live on AWS, we prove inspected firewall egress, PrivateLink DMZ dual-ingress, zero-downtime **Bring Your Own Key (BYOK)** KMS rotation, and External OIDC SSO across both CLI and Web Console.

*(Part 02 of our **AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet** series — written to stand completely on its own, showing how regulated platform and InfoSec teams separate ownership cleanly on AWS.)*

---

## 1. Why a Bare NAT Gateway Fails Banking Review — and Why Pure Zero-Egress Breaks First

When platform teams harden cloud Kubernetes for financial services or regulated healthcare, the first instinct is usually binary: drop workers behind a standard NAT Gateway, or toggle strict **zero-egress** (`--properties zero_egress:true`) to cut off the internet completely.

Both shortcuts collide with production reality:

- **A bare NAT Gateway fails InfoSec egress review:** Outbound traffic leaves the cluster without domain allowlisting, TLS Server Name Indication (SNI) inspection, or centralized drop alerts. If a compromised container attempts data exfiltration, a bare NAT Gateway forwards the packet silently.
- **Pure zero-egress breaks cloud identity and registries on Day 1:** Regional AWS VPC Endpoints cover core AWS APIs such as S3, ECR, KMS, STS, and AWS Systems Manager (SSM). However, cloud Identity Providers (Microsoft Entra ID, Okta, Amazon Cognito) and Red Hat container registries (`quay.io`, `registry.redhat.io`) do not offer regional VPC Endpoints — so pure zero-egress breaks Web Console SSO and operator pulls unless you also run an internal image mirror and a private IdP.

That trade-off flips the default narrative for regulated banks. **Centralized inspected egress with strict FQDN allowlisting is the real banking production norm**, while strict zero-egress belongs specifically to air-gap-adjacent enclaves running private mirrors and private IdPs.

> **Live Build Context at a Glance**
> - **Cloud Footprint:** ROSA HCP 4.22.25 (Kubernetes v1.35.10) across 4 AWS accounts and 3 VPCs in us-east-1, running 2× m5.xlarge Multi-AZ Worker Nodes with zero public IP footprint in Workload *(all account IDs, domain names, and our test /32 IP are sanitized consistently across diagrams and captures)*.
> - **Lab-to-Production Honesty:** Every control below ran live on AWS — IAM Identity Center, AWS RAM, Transit Gateway Appliance Mode, AWS Network Firewall, PrivateLink DMZ, WAFv2, live BYOK rotation, and Cognito OIDC. Lab simplifications are noted inline: imported v1/v2 256-bit key bytes used `openssl rand 32` instead of a physical FIPS 140-3 Level 3 Hardware Security Module (HSM), the internal Route leaf cert is self-signed, the EventBridge alert rule has no downstream SNS/SIEM target attached, and our lab delegated records from a pre-existing apex zone rather than hosting a separate production Public Route 53 zone inside NetOps.

To keep multi-account ownership effortless to trace, Figure 1 maps **who owns what** across all four accounts and three VPCs (VPC 1 Workload, VPC 2 Egress Inspection, VPC 3 Ingress DMZ) using one color per account. Figures 4 and 8 then walk live outbound and inbound packets step-by-step across those exact same boundaries:

![4-Account AWS SRA Ownership Map for Private ROSA HCP](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/00-h2-aws-sra-3vpc-inspected-egress-dmz-arch.png?v=2)

*Figure 1: Four-account AWS SRA ownership map — Red Hat SRE operates the Hosted Control Plane, Mgmt / Payer stays strictly on Organizations, billing, and governance (where SCPs do not apply), InfoSec / NetOps owns VPCs 1–3, Route 53 DNS, and every internet edge, and Workload / PlatformOps runs Worker Nodes, App Pods, and Internal NLBs inside NetOps's RAM-delegated subnets.*

> **Key Takeaway:** Regulated cloud OpenShift starts at the AWS account boundary — putting every VPC, firewall, and public edge inside NetOps prevents workload teams from ever opening an internet shortcut by accident.

---

## 2. Executive Control Map: What Changes From Day-1 Baseline to Banking Standard

Hardening our [Part 01 Day-1 evaluation baseline](https://dev.to/michlin0825/from-bare-metal-to-managed-cloud-without-starting-over-designing-your-rosa-hcp-baseline-pgo) for banking review is not a single `--private` flag. A private subnet without account separation still lets a compromised cluster administrator attach an Internet Gateway or launch a public load balancer in seconds, so CISOs expect eight control planes to tighten together:

![CISO Control Matrix and AWS KMS Custody Ladder](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/01-h2-ciso-control-matrix.png)

*Figure 2: Eight live infrastructure upgrades from Part 01 to Part 02 (Panel A), paired with the 3-rung AWS KMS custody ladder and our explicit banking audit scope boundary (Panel B).*

Four non-negotiable security gates anchor the entire perimeter:

1. **Enforced Separation of Duties:** InfoSec / NetOps owns all three VPCs, route tables, firewalls, and public edge controls. Platform engineers in Workload cannot alter routing or expose a public endpoint even with full OpenShift cluster-admin privileges.
2. **Three-Lane Outbound Discipline:** Control-plane traffic and regional AWS service calls stay off the internet on PrivateLink and VPC Endpoints, forcing only approved external FQDNs through centralized firewall inspection.
3. **Isolated Ingress DMZ Over PrivateLink:** Inbound internet traffic terminates in a dedicated NetOps DMZ VPC and crosses into Workload strictly over cross-account AWS PrivateLink, preserving end-to-end encryption all the way into App Pods.
4. **Customer-Owned Encryption and External Identity:** The bank owns and rotates the imported `Origin: EXTERNAL` KMS key encrypting etcd with zero cluster downtime, while federated External OIDC replaces static cluster passwords across both CLI and Web Console.

> **Key Takeaway:** Treating separation of duties, inspected egress, isolated DMZ ingress, and customer-owned keys as one coupled design eliminates the single-account blast radius that stalls banking approvals.

---

## 3. Pillar 1: Four-Account Ownership & Three-Lane Inspected Egress

A banking perimeter fails the moment one administrator holds keys to both the network firewall and the workloads sitting behind it. Here is how we separate human access, delegate private subnets safely, and isolate outbound cluster traffic into three verifiable lanes.

### Real Multi-Account Separation via AWS IAM Identity Center

Inside AWS Organizations, we excluded our Mgmt / Payer account (999999999999) from routine human login and runtime DNS — because AWS Service Control Policies (SCPs) do not apply to the Management account, AWS SRA reserves it strictly for Organizations, consolidated billing, and governance — and provisioned two scoped **AWS IAM Identity Center** permission sets: `NetOps-VPC-Admin` bound strictly to NetOps (111111111111) and `PlatformOps-ROSA-Admin` bound strictly to Workload (222222222222):

![AWS IAM Identity Center Multi-Account Role Separation](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/01b-h2-live-aws-sso-multi-account-separation.png)

*Figure 3: Live AWS IAM Identity Center portal verifying separate permission sets for NetOps (111111111111) and Workload (222222222222), with Mgmt / Payer absent from daily SSO.*

NetOps provisions **Workload VPC (VPC 1, 10.0.0.0/16)** with zero IGWs and zero NAT Gateways, creates both Private Route 53 Hosted Zones, and shares the two private worker subnets (10.0.10.0/24 and 10.0.11.0/24) into Workload via **AWS Resource Access Manager (RAM)**. Workload then adds the account-local `kubernetes.io/role/internal-elb=1` tag onto those shared subnets so OpenShift can provision Internal NLBs.

Why does NetOps own VPC 1 and delegate subnets via AWS RAM even though NetOps runs zero workloads there?

- **Hard IAM Boundary:** Workload engineers can deploy EC2 workers and Internal NLBs inside the shared subnets, yet AWS blocks them from attaching an IGW, creating a NAT Gateway, or modifying VPC route tables.
- **Shared Endpoint Economics:** Additional workload accounts reuse NetOps's 10 VPC Endpoints and Transit Gateway attachment rather than duplicating roughly $168/month per account (~$131/month across 9 two-AZ Interface endpoints plus ~$37/month per Transit Gateway attachment; the S3 Gateway endpoint is $0).
- **Central IP and DNS Hygiene:** NetOps owns RFC 1918 IP address management and Private Hosted Zones in one place, preventing CIDR collisions across clusters.

### How the Three Outbound Lanes Work Physically

Security teams often worry that tightening outbound egress will disrupt Red Hat's managed control plane. On ROSA HCP, every outbound packet from a Worker Node takes one of three isolated lanes — and notice in Figure 4 that Mgmt / Payer is never touched on egress:

| Outbound Lane | Destination Traffic | Physical Network Path | Touches Firewall / NAT? |
| :--- | :--- | :--- | :---: |
| **Lane 1: Control Plane** | `kube-apiserver` & Konnectivity (`.hypershift.local`) | Worker Node (`kubelet`) → NetOps PrivateLink ENI in VPC 1 → Red Hat Hosted Control Plane | **No** |
| **Lane 2: Regional AWS APIs** | Worker & App Pod AWS calls (Private ECR, EBS KMS, STS, S3, SSM) | Worker Node → 10 NetOps VPC Endpoints in VPC 1 (1 S3 GW + 9 Interface) → Regional Services | **No** |
| **Lane 3: Internet & Cloud IdPs** | Red Hat registries (`quay.io`, `registry.redhat.io`), Amazon Cognito OIDC | Worker Node (0.0.0.0/0) → Transit Gateway (Appliance Mode) → Network Firewall → IPS DROP or NAT + IGW in VPC 2 | **Yes (STRICT_ORDER Allowlist)** |

![Outbound Egress Packet Walk Across 3 Lanes and NetOps IDS/IPS](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/00b-h2-egress-packet-walk.png)

*Figure 4: Outbound egress packet walk across all three lanes — Control Plane stays on VPC 1 PrivateLink, worker-side AWS APIs traverse 10 VPC Endpoints, and 0.0.0.0/0 exits through NetOps Transit Gateway and Network Firewall in VPC 2.*

Keeping Lane 2 on VPC Endpoints avoids NAT Gateway ($0.045/GB) and firewall inspection data charges (S3 Gateway is $0/GB, and Interface endpoints drop data processing to $0.01/GB). Note one subtle ROSA HCP boundary: VPC 1's KMS Interface Endpoint keeps worker and app-pod KMS calls private, whereas **etcd BYOK KMS encryption calls originate directly from Red Hat's Hosted Control Plane** (as CloudTrail proves in Figure 14).

On Lane 3, **Transit Gateway Appliance Mode** is mandatory on the **Egress Inspection VPC (VPC 2, 10.10.0.0/16)** attachment. Without it, return packets from a NAT Gateway in AZ-a can cross back through a different AZ's firewall endpoint, causing stateful inspection to drop asymmetric TCP flows silently. Appliance Mode pins both directions of every flow to the exact same firewall AZ endpoint:

![AWS VPC Transit Gateway Inspection Attachment With Appliance Mode Enabled](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/04b-h2-live-aws-tgw-appliance-mode.png)

*Figure 5: NetOps VPC Console confirming both Transit Gateway attachments (`rosa-h2-tgw-att-inspection` and `rosa-h2-tgw-att-workload`) active with Appliance Mode enabled on VPC 2.*

*(Architecture note: AWS now also offers native Transit Gateway-attached Network Firewall endpoints that remove the separate VPC 2 wrapper for newer AWS-native designs. We built the textbook 3-tier Inspection VPC here because it remains the standard AWS SRA blueprint for banks that also chain third-party next-generation firewalls behind Gateway Load Balancer.)*

### Live Battle Scar #1: The AWS Network Firewall HOME_NET Trap

- **Symptom:** During our live build, `rosa-h2` reported `State: ready` cleanly (because Lane 1 runs over VPC 1 PrivateLink), yet `oc get nodes` stayed empty while ROSA HCP AutoRepair quietly terminated and replaced six m5.xlarge Worker Nodes in a loop.
- **Root Cause:** Checking `/aws/network-firewall/rosa-h2-alerts` showed AWS Network Firewall dropping `quay.io`, `registry.redhat.io`, and `console.redhat.com` with `aws:drop_established` despite all three sitting inside our allowlist. Stateful domain list rule groups (`rules_source_list`) default their internal `$HOME_NET` source variable strictly to **VPC 2's CIDR (10.10.0.0/16)** — so spoke packets arriving across Transit Gateway from VPC 1 (10.0.0.0/16) skipped the allowlist completely.
- **Fix:** Overriding `HOME_NET` explicitly with both VPC 1 and VPC 2 CIDRs resolved the drops in one second, and both Multi-AZ Worker Nodes joined Ready under two minutes later:

```hcl
resource "aws_networkfirewall_rule_group" "egress_allowlist" {
  provider = aws.netops
  name     = "${var.cluster_name}-egress-allowlist"
  type     = "STATEFUL"
  capacity = 100

  rule_group {
    # Critical for TGW spoke inspection: include BOTH VPC 1 and VPC 2 CIDRs
    rule_variables {
      ip_sets {
        key = "HOME_NET"
        ip_set {
          definition = [var.vpc_cidr, var.egress_vpc_cidr]
        }
      }
    }
    stateful_rule_options { rule_order = "STRICT_ORDER" }
    rules_source {
      rules_source_list {
        generated_rules_type = "ALLOWLIST"
        target_types         = ["TLS_SNI", "HTTP_HOST"]
        targets = [
          ".quay.io", ".rhcloud.com", ".redhat.io", ".redhat.com",
          ".openshift.com", ".openshiftapps.com", ".cloudfront.net",
          ".amazonaws.com", ".amazoncognito.com",
        ]
      }
    }
  }
}
```

In the NetOps Console, verify **Source IPs:** 10.10.0.0/16, 10.0.0.0/16 alongside all nine approved domains before launching workers:

![AWS Network Firewall Rule Group With HOME_NET Override and 9 Allowlisted Domains](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/04-h2-live-aws-network-firewall-allowlist.png)

*Figure 6: Live NetOps AWS Network Firewall rule group (`rosa-h2-egress-allowlist`) showing both VPC CIDRs under Source IPs and all nine approved Red Hat and Amazon Cognito domains.*

To verify all three lanes on the wire, we ran our egress checks from our zero-public-IP **SSM Bastion** (`rosa-h2-ssm-bastion` at 10.0.10.34, inside NetOps's RAM-shared worker subnet shown in Figure 1). Look for four live proofs below: 0 IGWs / 0 NATs with 11 active VPC Endpoints on VPC 1 (10 regional + 1 ROSA HCP PrivateLink), Multi-AZ App Pods running from Private ECR, `https://example.com` dropped (`exit=28`) with a live CloudWatch ALERT (`verdict: "drop"`), and allowlisted Amazon Cognito returning HTTP 200:

![Live 3-Lane Inspected Egress Proof and CloudWatch Drop Alert](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/02a-h2-live-firewall-deny-vs-allow-and-ecr.png)

*Figure 7: Live wire proof from the zero-public-IP SSM Bastion confirming 0 IGWs, 0 NATs, 11 VPC Endpoints on VPC 1, Private ECR pods running, `example.com` dropped with CloudWatch ALERT JSON, and Cognito returning HTTP 200.*

### Live Battle Scar #2: Shared VPC Two-Sided IAM & Virgin Control Tower Accounts

Launching ROSA HCP into freshly vended AWS Organizations member accounts surfaced two Day-0 IAM traps that stop first-time Shared VPC installs cold:

1. **Two-sided `sts:AssumeRole` on reusable Installer Role:** While `rosa create operator-roles` grants Shared VPC assume-role policies to new operator roles, a pre-existing `ManagedOpenShift-HCP-ROSA-Installer-Role` does not receive them automatically. Attach both NetOps Route 53 and VPC Endpoint assume-role policies before cluster creation — and detach them before `rosa delete operator-roles` to prevent IAM `DeleteConflict` errors.
2. **Missing ELB service-linked role in virgin accounts:** Fresh Control Tower member accounts that have never created a load balancer fail `rosa create cluster` with `CLUSTERS-MGMT-400` until `aws iam create-service-linked-role --aws-service-name elasticloadbalancing.amazonaws.com` is run once in each virgin member account (both Workload and NetOps).

With IAM prerequisites cleared, four perimeter flag groups lock the cluster down at creation time — private API and ingress, cross-account Shared VPC roles and Private Hosted Zones, BYOK etcd KMS encryption, and External OIDC auth:

```bash
# Key perimeter flags shown; STS account/operator role ARNs, OIDC ID, & CIDRs omitted for brevity
rosa create cluster --cluster-name rosa-h2 --hosted-cp \
  --private --default-ingress-private \
  --region us-east-1 --version 4.22.25 --compute-machine-type m5.xlarge \
  --replicas 2 --subnet-ids "${SUBNET_1A},${SUBNET_1B}" \
  --base-domain "${RESERVED_DOMAIN}" \
  --route53-role-arn "arn:aws:iam::111111111111:role/rosa-h2-shared-vpc-route53-role" \
  --vpc-endpoint-role-arn "arn:aws:iam::111111111111:role/rosa-h2-shared-vpc-vpce-role" \
  --additional-allowed-principals "${R53_ROLE_ARN},${VPCE_ROLE_ARN}" \
  --hcp-internal-communication-hosted-zone-id "${HCP_HZ_ID}" \
  --ingress-private-hosted-zone-id "${INGRESS_HZ_ID}" \
  --etcd-encryption --etcd-encryption-kms-arn "${BYOK_KMS_ARN}" \
  --external-auth-providers-enabled \
  --billing-account 999999999999 --mode auto --yes
```

Passing **both** `--private` and `--default-ingress-private` guarantees that neither the OpenShift API nor the default Ingress router exposes a public endpoint inside Workload VPC (VPC 1).

> **Key Takeaway:** Delegating private subnets from NetOps via AWS RAM — paired with Transit Gateway Appliance Mode and an explicit dual-CIDR `HOME_NET` override — enforces strict egress governance without touching Red Hat's PrivateLink control plane.

---

## 4. Pillar 2: Separate NetOps Ingress DMZ VPC & End-to-End Encrypted Dual-Ingress

Regulated banks rarely terminate internet traffic directly inside the application VPC. Placing every public IP, WAFv2 WebACL, and public ACM certificate inside NetOps's dedicated **Ingress DMZ VPC (VPC 3, 10.20.0.0/16)** lets InfoSec inspect and block hostile traffic before a single packet reaches Workload.

Inside Workload VPC (VPC 1), our non-root UBI 9 App Pod (`Deployment/h2-banking-demo`, scheduled across AZs with `podAntiAffinity` and mounting OpenShift's automatic Service Serving Certificate on `/var/run/secrets/serving-cert`) sits behind two strictly **Internal NLBs**: OpenShift's `router-default` and our `Service/partner-tcp-gateway`. Workload exposes both Internal NLBs as cross-account AWS PrivateLink Endpoint Services restricted strictly to NetOps (111111111111).

Figure 8 walks both inbound paths left-to-right across strictly two accounts — four NetOps perimeter hops (Route 53 DNS, WAFv2 or /32 SG Lock, DMZ ALB/NLB, and PrivateLink VPC 3 ENI) into two Workload cluster hops (Internal NLB and App Pod), confirming neither Red Hat SRE nor Mgmt / Payer sits on the application ingress path:

![Inbound Ingress Packet Walk Across NetOps DMZ, PrivateLink, and App Pod](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/00c-h2-ingress-packet-walk.png)

*Figure 8: Dual-path inbound ingress walk — Path 1 fronts Public HTTP/HTTPS with NetOps Route 53 DNS, WAFv2, and DMZ ALB into Workload App Pod :8443 (`reencrypt`), while Path 2 locks non-HTTP Partner TCP to a /32 SG across a shared DMZ NLB and PrivateLink path (:22 SFTP and :9878 FIX TLS).*

Checking the NetOps EC2 Console confirms the physical boundary: both internet-facing load balancers (`rosa-h2-dmz-alb` and `rosa-h2-dmz-nlb`) live exclusively inside NetOps's Ingress DMZ VPC (VPC 3) across two AZs, leaving Workload at zero public load balancers:

![NetOps EC2 Load Balancers in Dedicated Ingress DMZ VPC](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/05a-h2-live-aws-dmz-vpc-alb-and-nlb.png)

*Figure 9: NetOps EC2 Console (111111111111) showing both DMZ ALB and DMZ NLB active across two AZs in VPC 3 (10.20.0.0/16), leaving zero public load balancers in Workload (222222222222).*

### Path 1 — Public HTTP/HTTPS: WAFv2 + DMZ ALB → PrivateLink → Internal NLB → App Pod :8443

Customer-facing banking portals (`portal.h2.example-bank.com`) need Layer 7 attack filtering at the outer edge alongside zero cleartext hops inside the cluster.

On Path 1, our NetOps **DMZ ALB** attaches WAFv2 (`AWSManagedRulesSQLiRuleSet` and `AWSManagedRulesCommonRuleSet`), terminates public TLS 1.3 with an ACM certificate, and forwards HTTPS across the PrivateLink VPC 3 ENI into Workload's Internal NLB (`router-default`). Inside OpenShift, `Route/retail-web-portal` enforces `tls.termination: reencrypt` using an internal leaf certificate (self-signed in our lab; issued by an enterprise internal CA in production) and OpenShift's service CA (`openshift-service-ca/signing-cabundle`, key `ca-bundle.crt`), re-encrypting every request straight into App Pod :8443.

Live external requests against `portal.h2.example-bank.com` prove both halves on the wire — clean traffic reaches the TLS pod (`"tls_pod": true`), while a SQL injection probe is stopped at the NetOps edge before touching PrivateLink:

![Live HTTP Reencrypt Route and WAFv2 HTTP 200 vs 403 Proof](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/05b-h2-live-dmz-http-reencrypt-waf-200-vs-403.png)

*Figure 10: Live external HTTPS proof on `portal.h2.example-bank.com` — clean GET returns HTTP/2 200 with `"tls_pod": true`, while a SQL injection probe (`?id=1' OR '1'='1`) is blocked with HTTP/2 403 by NetOps WAFv2.*

### Live Battle Scar #3: ALB IP-Target Health Checks Against OpenShift HAProxy

- **Symptom & Cause:** AWS ELBv2 ALBs strictly cap `health_check.matcher` to HTTP 200–499, rejecting 503. When our DMZ ALB probes OpenShift's `router-default` Internal NLB over PrivateLink using the ENI's IP as the HTTP `Host` header, HAProxy replies 503 because no Route matches a raw IP.
- **Impact:** Although ALB fails open so valid `Host: portal.h2.example-bank.com` traffic still succeeds, fail-open only triggers when *all* targets are unhealthy — which disables automatic per-AZ unhealthy-target eviction.
- **Production Alternatives for Green Per-AZ Health Checks:**
  - **Amazon CloudFront VPC Origins + WAF:** Simplest modern option for HTTP-only portals, reaching the Internal NLB directly without an intermediate ALB.
  - **AWS Load Balancer Operator:** Targets OpenShift router pod IPs directly on `:1936/healthz` for native green checks.
  - **Workload LBs + AWS Firewall Manager:** Fits enterprises permitting self-service LBs inside Workload accounts under central WAF policy (single-VPC RAM teams must also tag public DMZ subnets with `kubernetes.io/role/elb=1`).

### Path 2 — Non-HTTP Partner TCP: /32 SG Lock + DMZ NLB (:22 SFTP & :9878 FIX TLS)

Banking integration estates also carry non-HTTP partner protocols — SFTP batch drops on TCP port 22 and **Financial Information eXchange (FIX)** messaging over TLS on port 9878 — that cannot traverse an HTTP ALB or OpenShift Route.

As shown in Path 2 of Figure 8, both protocols share the exact same six physical hops: `fix.h2.example-bank.com` Route 53 DNS → NetOps /32 SG Lock → DMZ NLB (`rosa-h2-dmz-nlb`) → PrivateLink VPC 3 ENI → Workload Internal NLB (`partner-tcp-gateway`) → App Pod. The DMZ NLB Security Group locks inbound traffic strictly to the partner's /32 CIDR (203.0.113.10/32, with zero 0.0.0.0/0 rules).

They differ only in listener encryption mode: port 22 forwards raw TCP passthrough straight into the App Pod's SSH/SFTP listener on port 2222, while port 9878 terminates the ACM certificate at the DMZ NLB and forwards over a `protocol: TLS` Target Group — re-encrypting transit across PrivateLink into the App Pod's Service Serving Certificate on port 9878.

Setting `externalTrafficPolicy: Local` alongside cross-zone load balancing on `Service/partner-tcp-gateway` avoids extra node-to-node hops and prevents Multi-AZ blackholing without giving Workload a public IP:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: partner-tcp-gateway
  namespace: h2-dmz
  annotations:
    service.beta.kubernetes.io/aws-load-balancer-type: "nlb"
    service.beta.kubernetes.io/aws-load-balancer-internal: "true"
    service.beta.kubernetes.io/aws-load-balancer-cross-zone-load-balancing-enabled: "true"
spec:
  type: LoadBalancer
  externalTrafficPolicy: Local
  selector:
    app: h2-banking-demo
  ports:
    - { name: sftp, port: 22, targetPort: 2222, protocol: TCP }
    - { name: fix-tls, port: 9878, targetPort: 9878, protocol: TCP }
```

Live external wire tests against `fix.h2.example-bank.com` confirm the /32 Security Group lock, end-to-end TCP reachability on port 22 returning our pod's SFTP banner, and ACM-verified end-to-end TLS into the pod on port 9878 — returning `Verify return code: 0 (ok)`:

![Live /32 Partner Edge NLB SFTP and End-to-End FIX TLS Proof](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/05c-h2-live-dmz-nlb-cidr-lock-sftp-and-e2e-fix-tls.png)

*Figure 11: Live external proof on `fix.h2.example-bank.com` confirming zero 0.0.0.0/0 rules, SFTP banner reachability on port 22 (`SSH-2.0-OpenSSH_9.6 Bank-SFTP-Gateway`), and verified E2E FIX TLS on port 9878 — `Verify return code: 0 (ok)` with `TLS_POD=1`.*

> **Key Takeaway:** Terminating public HTTP and partner TCP inside NetOps's Ingress DMZ VPC (VPC 3) over cross-account PrivateLink keeps Workload at zero public IPs while preserving end-to-end encryption all the way to the App Pod.

---

## 5. Pillar 3: Live Zero-Downtime BYOK KMS Rotation & Full External OIDC SSO

A locked-down network perimeter still fails banking review if AWS owns the etcd encryption key material or engineers share static cluster-admin passwords. Pillar 3 closes both custody and identity gates live on the running cluster.

### Customer-Owned Keys (Origin: EXTERNAL) With Live On-Demand Rotation

Regulators frequently require banks to generate etcd encryption keys inside their own on-premises HSMs (`Origin: EXTERNAL`) so the institution retains custody and a cryptographic kill-switch. Because ROSA HCP's `--etcd-encryption-kms-arn` is immutable after cluster creation, many teams assume imported BYOK keys cannot be rotated without rebuilding the cluster.

AWS KMS resolves that natively: on symmetric `Origin: EXTERNAL` keys, importing fresh 256-bit material (`aws kms import-key-material --import-type NEW_KEY_MATERIAL`) and calling `aws kms rotate-key-on-demand` rotates encryption on the **exact same Key ID and ARN**. Older ciphertexts decrypt transparently under `NON_CURRENT` material while new writes encrypt under `CURRENT` material.

At cluster creation, we tagged our `aws_kms_external_key` with `red-hat=true` (required by `ROSAKMSProviderPolicy`) and deployed a $0 Amazon EventBridge rule watching for key eviction or expiration (ready to route alerts to SNS, Slack, or SIEM in production). We then proved zero-downtime rotation live on `rosa-h2`:

1. Created a pre-rotation Secret (`bank-ledger-v1`) under key material v1 (`25631039...`).
2. Imported fresh 256-bit key material v2 (`a7310e5a...`) and executed `aws kms rotate-key-on-demand`.
3. Created a post-rotation Secret (`bank-ledger-v2`) and verified **both** Secrets decrypted cleanly with zero downtime.

In the terminal capture below, verify the private cluster flags, cert-free Cognito OIDC login, `aws kms list-key-rotations` showing v1 (`NON_CURRENT`) and v2 (`CURRENT ON_DEMAND`), and uninterrupted Secret continuity:

![Live Private ROSA HCP, Cert-Free Cognito OIDC, and BYOK v1-to-v2 Rotation](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/02b-h2-live-rosa-private-oidc-byok-rotation.png)

*Figure 12: Live terminal proof combining `rosa describe` (Private, ExternalAuth, and EtcdKMS enabled), cert-free Cognito OIDC `oc whoami`, `aws kms list-key-rotations`, and zero-downtime `bank-ledger-v1` and `bank-ledger-v2` Secret reads.*

In the Workload AWS KMS Console, confirm both imported key material versions coexisting on the exact same immutable key ARN (`d1ade6a7-...`), with 24 of 25 on-demand rotations remaining:

![AWS KMS Console Showing Imported v1 and v2 Key Materials on Same Immutable ARN](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/03b-h2-live-aws-kms-byok-key-detail.png)

*Figure 13: Workload AWS KMS Console (222222222222) showing `a7310e5a...` (Current) and `25631039...` (Non current) active on the same immutable BYOK KMS key.*

Console state proves the key rotated; AWS CloudTrail (~$0.01 in KMS API calls) supplies the cryptographic proof auditors ask for, confirming Red Hat's FIPS-140 Hosted Control Plane `kms-provider` actively called `Encrypt` using our newly rotated v2 `keyMaterialId`. Matching `Decrypt` events log whenever API servers unwrap Data Encryption Keys (DEKs) on restart or cache expiry:

![AWS CloudTrail Event Record Showing Red Hat FIPS-140 kms-provider Encrypting With v2 Material](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/03-h2-live-aws-cloudtrail-byok-decrypt.png)

*Figure 14: Expanded AWS CloudTrail Event Record proving Red Hat's FIPS-140 Hosted Control Plane (Go 1.22.12 on RHEL 9.5 with `X:strictfipsruntime`, STS role `rosa-h2-kube-system-kms-provider`) executing `Encrypt` under rotated v2 `keyMaterialId` `a7310e5a...`.*

*Honest BYOK and FIPS audit boundaries:*

- **HSM Custody:** In production, the 256-bit key material originates inside redundant on-premises FIPS 140-3 Level 3 HSMs with automated re-import runbooks rather than `openssl rand 32`.
- **KMS v2 DEK Caching:** Kubernetes KMS v2 caches DEKs in API-server memory, so disabling a KMS key stops new DEK wraps immediately and blocks reads once API servers restart or cache entries expire rather than invalidating in-memory secrets instantaneously.
- **Control Plane vs. Worker FIPS Scope:** The `X:strictfipsruntime` user agent in Figure 14 reflects Red Hat's Hosted Control Plane `kms-provider`. Banks mandating FIPS 140-3 mode across Worker Nodes as well pass `--fips` at `rosa create cluster` time.

### Full External OIDC SSO (CLI, Web Console, & Day-2 Operations)

Passing `--external-auth-providers-enabled` removes OpenShift's built-in OAuth server and delegates authentication straight to an enterprise OIDC provider. Because NetOps's Network Firewall allowlists `.amazoncognito.com` and `.amazonaws.com`, **Amazon Cognito OIDC runs natively across both CLI and Web Console** with zero extra identity infrastructure.

To eliminate a classic false-positive test trap — where a break-glass kubeconfig's X.509 client certificate silently authenticates the session before Kubernetes ever checks a `--token` JWT — we validated CLI access with a **strictly cert-free kubeconfig**, confirming `oc whoami` returned `platform-eng@example-bank.com` and `oc auth can-i get nodes` returned yes via the `cluster-admins` Cognito group binding.

We then tunneled to the private OpenShift Web Console through our zero-public-IP **SSM Bastion** (`rosa-h2-ssm-bastion`) and logged in interactively via Cognito Hosted UI — confirming only our two private Shared-VPC Multi-AZ Worker Nodes in Ready state:

![Private OpenShift Web Console Logged In via Amazon Cognito External OIDC SSO](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/02c-h2-live-ocp-console-cognito-oidc-sso.png)

*Figure 15: Live private OpenShift 4.22.25 Web Console authenticated as `platform-eng@example-bank.com` via Amazon Cognito External OIDC SSO, displaying only the two private Multi-AZ Worker Nodes (10.0.10.36 and 10.0.11.100) in Ready state.*

> **Day-2 Private Operator Access: How Engineers Reach the Private Console & API**
> Moving both the OpenShift API (`api.<cluster>`) and default Ingress (`*.apps.rosa.<cluster>`) onto private VPC endpoints removes every public management IP — which raises a practical Day-2 question: how do SREs run `oc` and open the Web Console every morning?
> - **Enterprise Production Norm (Zero Tunneling):** Operators on the corporate network connect over **AWS Direct Connect** or **AWS Client VPN** routed via Transit Gateway into Workload VPC, while an **Amazon Route 53 Inbound Resolver Endpoint** forwards private DNS lookups (`*.openshiftapps.com` and `*.apps.rosa.*`) straight to the cluster's private hosted zone. Engineers browse the Console and run `oc` natively with zero local proxies.
> - **Zero-SSH Cloud Lab & Break-Glass Pattern (Used in Parts 02–05):** Without corporate Direct Connect, a zero-public-IP **AWS Systems Manager (SSM) Bastion** inside the private VPC provides IAM-audited port forwarding (`AWS-StartPortForwardingSessionToRemoteHost`, zero port 22, zero SSH keys) to the private API and Ingress NLB. One local Chromium flag (`--host-resolver-rules="MAP *.apps.rosa.<domain> 127.0.0.1"`) maps every private OpenShift Console, Metrics, and RHOAI Dashboard hostname cleanly over that single tunnel while keeping public Cognito OIDC redirects flowing natively to AWS.

### Live Battle Scar #4: Real Day-2 Break-Glass Expiry

Right around the 3.5-hour mark during our build, our Day-0 break-glass X.509 certificate expired on schedule (`Unauthorized`). Instead of minting a second emergency credential, our Ingress DMZ deployment stage requested a fresh Cognito OIDC JWT for `platform-eng@example-bank.com` and completed every remaining `oc` operation under federated SSO — proving live that break-glass stays strictly for Day-0 bootstrap and emergencies while External OIDC owns Day-2 operations.

> **Key Takeaway:** On-demand BYOK rotation eliminates the immutable-ARN objection to customer-owned etcd keys, while cert-free CLI and tunneled Web Console proofs verify External OIDC without silent X.509 fallback.

---

## 6. Objective Evaluation Criteria & Banking Audit Scope Honesty

No single perimeter design fits every regulated institution. Comparing three concrete decision axes helps match perimeter controls to a bank's compliance bar without over-engineering:

| Decision Axis | Option A (Standard / Norm) | Option B (High-Isolation Variant) | Trade-Off Trigger |
| :--- | :--- | :--- | :--- |
| **Outbound Egress** | **Inspected Egress** (0-IGW VPC 1 → TGW Appliance Mode + Network Firewall FQDN Allowlist) | **Zero-Egress Enclave** (`zero_egress:true` + internal mirror + private IdP) | Cloud IdPs and external Red Hat registries require Option A; fully disconnected enclaves use Option B. |
| **etcd Key Custody** | **AWS KMS CMK** or **BYOK (`Origin: EXTERNAL`)** with live on-demand rotation | **AWS CloudHSM** (~$2.3K/mo 2-AZ HA) or **External Key Store (XKS)** | BYOK satisfies on-prem key generation; CloudHSM/XKS fits mandates forbidding key bytes in AWS KMS. |
| **Ingress Perimeter** | **Separate NetOps DMZ VPC** (WAFv2 + DMZ ALB + /32 DMZ NLB via PrivateLink) | **CloudFront VPC Origins + WAF** (HTTP only) or **Workload LBs + Firewall Manager** | Zero-public-IP Workload mandates across HTTP + TCP require Option A; pure HTTP portals simplify cleanly with CloudFront. |

- **Where Option A (This Architecture) Fits Best:** Fits roughly 80%+ of regulated banks and insurers running cloud IdPs (Entra ID, Okta, Cognito), mixed HTTP plus partner TCP workloads, and InfoSec policies mandating zero public IPs inside workload accounts.
- **Where Option B Fits Best:** Fits air-gap-adjacent enclaves operating private container mirrors and private IdPs (`zero_egress`), institutions contractually barred from importing key bytes into AWS KMS (CloudHSM/XKS), or pure HTTP workloads adopting CloudFront VPC Origins.

> **Beyond These Four Infrastructure Gates (Banking Audit Scope Honesty)**
> Clearing account separation, inspected egress/DMZ ingress, BYOK etcd encryption, and External OIDC closes **four foundational cloud-infrastructure audit gates** — not an entire banking security examination. A full production audit still pairs this perimeter with:
> - **Immutable Audit & SIEM Retention:** Forwarding OpenShift audit logs, CloudTrail, VPC Flow Logs, and Network Firewall alerts into centralized SIEM / Write-Once-Read-Many (WORM) storage.
> - **Runtime & Supply-Chain Security:** Image signing, CVE admission gates, and runtime anomaly detection such as **Red Hat Advanced Cluster Security (RHACS)**.
> - **Application Data-Plane Controls:** Database/S3 Data Loss Prevention (DLP) scanning, short-lived application secrets rotation, and `NetworkPolicy` isolation between tenant namespaces.
> - **Governance & Resilience Drills:** Periodic IAM/RBAC recertification, change-management approvals, and cross-region Disaster Recovery failover drills (which we build and time end-to-end in Part 05).

---

## 7. Whiteboard Mental Model & Five-Point Production Checklist

The mental model we sketch for CISOs and AWS/Red Hat review boards is **The 4-Gate AWS SRA Banking Perimeter**:

1. **Zero-IGW Workload VPC (VPC 1) + Inspected Egress (VPC 2)** via Transit Gateway Appliance Mode and Network Firewall.
2. **Isolated Ingress DMZ (VPC 3)** over cross-account PrivateLink with end-to-end TLS into App Pods.
3. **Live-Rotated `Origin: EXTERNAL` BYOK etcd Keys** audited end-to-end in CloudTrail.
4. **Federated External OIDC Across CLI & Console** with short-lived break-glass access strictly for Day-0 bootstrap.

### Five-Point Regulated ROSA HCP Checklist

1. **Enforce real AWS IAM Identity Center separation:** Keep Mgmt / Payer (999999999999) strictly on Organizations, billing, and governance (zero daily SSO or runtime DNS), bind `NetOps-VPC-Admin` to VPCs 1–3, Route 53 DNS, and every internet edge, and hold Workload (222222222222) at zero public IPs.
2. **Override `HOME_NET` on centralized Network Firewall domain lists:** Include both Workload VPC (VPC 1) and Egress Inspection VPC (VPC 2) CIDRs alongside Transit Gateway Appliance Mode so worker registry pulls never enter silent AutoRepair loops.
3. **Clear Shared VPC & virgin-account IAM upfront:** Attach NetOps Route 53 and VPC Endpoint `AssumeRole` policies to reusable `ManagedOpenShift-HCP-ROSA-Installer-Role` and pre-create `AWSServiceRoleForElasticLoadBalancing` in each virgin member account.
4. **Preserve end-to-end encryption across PrivateLink DMZ ingress:** Pair NetOps WAFv2 + DMZ ALB with OpenShift `reencrypt` Routes (`"tls_pod": true`), and lock non-HTTP DMZ NLBs by partner /32 CIDR with ACM TLS re-encryption (`protocol: TLS` Target Group → App Pod Service Serving Certificate).
5. **Prove rotation and OIDC without false positives:** Test live `import-key-material` (`NEW_KEY_MATERIAL`) plus `rotate-key-on-demand` on the immutable KMS ARN against pre/post Secrets and CloudTrail `keyMaterialId`, and verify CLI OIDC using a strictly cert-free kubeconfig.

For regulated clusters in your organization, has InfoSec standardized on centralized inspected firewall egress or strict zero-egress VPC endpoints — and which control created the most friction during approval?

---

*Series Navigation: [← Part 01: Designing Your ROSA HCP Baseline](https://dev.to/michlin0825/from-bare-metal-to-managed-cloud-without-starting-over-designing-your-rosa-hcp-baseline-pgo) · **Part 02 (You Are Here)** · [Part 03: Dual-Lane Karpenter AutoNode & FinOps →](https://dev.to/michlin0825/rosa-hcp-karpenter-autonode-vs-cluster-autoscaler-cutting-compute-40-44k6)*

*Full Retina Edition & IaC Note: Read the [Full Retina Edition on GitHub Pages](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h2-rosa-hcp-regulated-perimeter/) to zoom any diagram, AWS Console screenshot, or CloudTrail JSON cleanly. Key Terraform, `rosa` CLI, and Kubernetes Service snippets are shown inline above; full turnkey Track H automation bundles stay private for live peer and hiring-manager walkthroughs on request, while our permanent open-source declarative IaC showcase remains available in [manifests/lab-a1 through lab-a5](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests).*
