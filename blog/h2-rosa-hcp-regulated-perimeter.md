---
title: "The Only Version Regulated Enterprises Accept: Private ROSA HCP Inside an AWS SRA Multi-Account Perimeter"
published: true
description: "Hardening AWS ROSA HCP 4.22.25 into a banking-grade 4-account, 3-VPC AWS Security Reference Architecture perimeter with 0 public IPs in the workload account — live-verified Transit Gateway Appliance Mode + AWS Network Firewall inspected egress, PrivateLink DMZ dual-ingress (WAF 403 vs. reencrypt 200 and /32 SFTP/FIX E2E TLS), zero-downtime BYOK KMS v1-to-v2 rotation, and Amazon Cognito External OIDC on CLI and Web Console."
tags: aws, security, openshift, kubernetes
series: "AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/h2-cover.png
---

An AWS private subnet with a bare NAT Gateway will not pass a banking security review. Placing worker nodes on private IP addresses still leaves unconstrained outbound internet egress, shared administrative credentials, and internet-facing load balancers sitting inside the same AWS account that holds production workloads.

In this walkthrough, we harden **Red Hat OpenShift Service on AWS with Hosted Control Planes (ROSA HCP)** 4.22.25 across **4 AWS accounts** and **3 VPCs** aligned with the **AWS Security Reference Architecture (AWS SRA)** — leaving the workload account with **0 Internet Gateways, 0 NAT Gateways, 0 public load balancers, and 0 public IP addresses**. Live across those accounts, we prove inspected firewall egress, end-to-end encrypted PrivateLink DMZ ingress (WAF 403 vs. HTTP 200 plus /32 SFTP and FIX TLS), zero-downtime **Bring Your Own Key (BYOK)** KMS rotation, and External OIDC SSO on both CLI and Web Console.

*(Part 02 of our **AWS ROSA HCP in Production: Managed OpenShift & Hybrid Fleet** series — written to stand completely on its own, showing how regulated platform and InfoSec teams separate ownership cleanly on AWS.)*

---

## 1. Why a Bare NAT Gateway Fails Banking Review — and Why Pure Zero-Egress Breaks First

When platform teams harden a cloud Kubernetes cluster for financial services or regulated healthcare, the first instinct is usually binary: either drop workers into a private subnet behind a standard NAT Gateway, or toggle a strict **zero-egress** mode (`--properties zero_egress:true`) that blocks all outbound internet access.

Both shortcuts collide with production reality:

- **A bare NAT Gateway fails InfoSec egress review:** Outbound connections leave the cluster without domain allowlisting, TLS Server Name Indication (SNI) inspection, or centralized drop alerting. If a compromised container attempts data exfiltration or downloads an unapproved binary, a bare NAT Gateway forwards the packet silently.
- **Pure zero-egress breaks modern identity and software delivery:** AWS PrivateLink VPC Endpoints cover core AWS APIs (Amazon S3, ECR, KMS, STS, EC2, ELB, and SSM), yet enterprise cloud Identity Providers — Microsoft Entra ID, Okta, and Amazon Cognito — as well as external Red Hat container registries (`quay.io`, `registry.redhat.io`) do not offer regional VPC Endpoints. Unless an enterprise runs both an internal container mirror and a fully private IdP (such as Red Hat Build of Keycloak or on-premises ADFS), pure zero-egress breaks Web Console SSO and operator pulls on Day 1.

That realization flips the default narrative for regulated banks. Rather than treating strict zero-egress as the universal target and inspected egress as a compromise, **centralized inspected egress with strict FQDN allowlisting is the real banking production norm**, while zero-egress belongs specifically to ultra-isolated enclaves that operate private mirrors and private IdPs.

> **Live Build Context at a Glance**
> - **Four-Account AWS SRA Topology (us-east-1):** Red Hat's SRE ROSA Service Account hosts the control plane, while our Management/Payer account (999999999999) handles consolidated billing and public Route 53 DNS with zero daily SSO roles. InfoSec/NetOps (111111111111) owns all 3 VPCs and every internet perimeter; Workload/PlatformOps (222222222222) runs ROSA HCP 4.22.25 (Kubernetes v1.35.10) on 2× m5.xlarge Multi-AZ workers with 0 IGWs, 0 NATs, 0 public LBs, and 0 public IPs. *(All 12-digit account IDs, domain names, and our /32 test IP are sanitized consistently across diagrams and captures.)*
> - **Lab-to-Production Honesty:** Every AWS control in this walkthrough ran natively on live cloud infrastructure — IAM Identity Center separation, RAM Shared VPC, Transit Gateway (TGW) Appliance Mode, 2-AZ AWS Network Firewall, cross-account PrivateLink DMZ, WAFv2, /32 Edge NLB, live BYOK v1-to-v2 key rotation, and Cognito CLI plus Web Console SSO. The only simulated step is generating the initial 256-bit key bytes via `openssl rand 32` rather than a physical on-premises FIPS 140-3 Level 3 HSM before AWS KMS import.

![4-Account AWS SRA Banking Perimeter for Private ROSA HCP](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/00-h2-aws-sra-3vpc-inspected-egress-dmz-arch.png)

*Figure 1: Our live 4-account, 3-VPC AWS SRA perimeter. Red Hat hosts the control plane over VPC-local PrivateLink; NetOps owns Shared VPC 10.0.0.0/16, Egress Inspection VPC 10.10.0.0/16, and Ingress DMZ VPC 10.20.0.0/16; Workload retains zero public IP footprint.*

---

## 2. Executive Control Map: What Changes From Day-1 Baseline to Regulated Banking Standard

Moving from our [Part 01 Day-1 evaluation baseline](https://dev.to/michlin0825/from-bare-metal-to-managed-cloud-without-starting-over-designing-your-rosa-hcp-baseline-pgo) to a CISO-ready perimeter changes eight distinct control planes simultaneously — from account separation and outbound inspection to key custody and human identity:

![CISO Control Matrix and AWS KMS Custody Ladder](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/01-h2-ciso-control-matrix.png)

*Figure 2: Eight concrete infrastructure upgrades verified live from Part 01 to Part 02 (Panel A) alongside the 3-rung AWS KMS custody ladder and our explicit banking audit scope boundary (Panel B).*

Four core architectural principles govern the entire build:

1. **Enforced Separation of Duties:** InfoSec (`NetOps-VPC-Admin` in account 111111111111) owns the VPCs, routing tables, Transit Gateway (TGW), AWS Network Firewall, WAF, AWS Certificate Manager (ACM) certificates, and public edge load balancers. Platform engineers (`PlatformOps-ROSA-Admin` in account 222222222222) cannot attach an Internet Gateway or open a public load balancer inside the workload VPC even with full cluster-admin access.
2. **Three-Lane Outbound Discipline:** Control-plane traffic stays VPC-local via 1 AWS PrivateLink endpoint; AWS service traffic stays private via 10 regional AWS VPC Endpoints (11 active VPC Endpoints total in 10.0.0.0/16, with zero NAT data processing tax); only approved external FQDNs traverse centralized TGW and AWS Network Firewall inspection.
3. **Separate Ingress DMZ Over PrivateLink:** Inbound internet traffic terminates in a dedicated NetOps DMZ VPC (10.20.0.0/16) and crosses into the zero-IGW Workload VPC strictly through cross-account AWS PrivateLink Endpoint Services, preserving end-to-end TLS all the way into OpenShift pods.
4. **Customer-Owned Encryption and External Identity:** The bank owns the raw 256-bit `Origin: EXTERNAL` KMS key material encrypting etcd, rotates it on demand with zero cluster downtime, audits every FIPS-140 KMS call in CloudTrail, and replaces static cluster passwords with federated External OIDC SSO plus auditable break-glass access.

---

## 3. Pillar 1: Four-Account Ownership & Three-Lane Inspected Egress

### Real Multi-Account Separation via AWS IAM Identity Center

In regulated environments, account boundaries mean little if one shared administrator role spans both networking and workloads. Inside AWS Organizations, we kept our Management/Payer account (999999999999) completely absent from daily SSO assignments and provisioned two scoped **AWS IAM Identity Center** permission sets — `NetOps-VPC-Admin` bound strictly to NetOps (111111111111) and `PlatformOps-ROSA-Admin` bound strictly to Workload (222222222222):

![AWS IAM Identity Center Multi-Account Role Separation](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/01b-h2-live-aws-sso-multi-account-separation.png)

*Figure 3: Live AWS IAM Identity Center portal proving strict separation between NetOps (111111111111) and Workload (222222222222), with the Management/Payer account excluded from routine human access.*

NetOps creates the 10.0.0.0/16 Shared Workload VPC (with 0 Internet Gateways and 0 NAT Gateways), creates both Private Route 53 Hosted Zones (for ingress and internal HCP resolution), and shares the two private worker subnets (10.0.10.0/24 in us-east-1a and 10.0.11.0/24 in us-east-1b) into Workload via **AWS Resource Access Manager (RAM)**. Workload applies the required account-local `kubernetes.io/role/internal-elb=1` tag onto those RAM-shared subnets so OpenShift's cloud controller can provision internal load balancers cleanly.

### How the Three Outbound Lanes Work Physically

A common misconception during security reviews is that tightening outbound egress risks breaking Red Hat's managed control plane. On ROSA HCP, outbound traffic separates cleanly into three independent lanes:

| Outbound Lane | Destination Traffic | Physical Network Path | Touches Firewall / NAT? |
| :--- | :--- | :--- | :---: |
| **Lane 1: Control Plane** | `kube-apiserver` & Konnectivity (`.hypershift.local`) | VPC-local AWS PrivateLink (1 PrivateLink VPC Endpoint) directly to Red Hat's ROSA Service Account | **No** |
| **Lane 2: AWS Services** | Amazon S3, ECR, KMS, STS, EC2, ELB, SSM (10 regional VPC Endpoints: 1 S3 Gateway + 9 Interface) | S3 Gateway Endpoint ($0) + regional Interface PrivateLink ENIs inside 10.0.0.0/16 | **No** |
| **Lane 3: External FQDNs** | Red Hat registries (`quay.io`, `registry.redhat.io`), Amazon Cognito OIDC | Default 0.0.0.0/0 → TGW (Appliance Mode) → 2-AZ AWS Network Firewall → per-AZ NAT GW → IGW in 10.10.0.0/16 | **Yes (STRICT_ORDER Allowlist)** |

Notice why **TGW Appliance Mode** is mandatory on the Inspection VPC (10.10.0.0/16) attachment. Without Appliance Mode, return packets arriving from a NAT Gateway in AZ-a can route back across TGW to a worker in AZ-b through a different firewall endpoint — causing stateful inspection to silently drop asymmetric TCP flows. Enabling Appliance Mode pins both directions of each flow to the exact same AWS Network Firewall AZ endpoint:

![AWS VPC Transit Gateway Inspection Attachment With Appliance Mode Enabled](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/04b-h2-live-aws-tgw-appliance-mode.png)

*Figure 4: NetOps VPC Console confirming both Transit Gateway attachments (`rosa-h2-tgw-att-inspection` and `rosa-h2-tgw-att-workload`) active, with Appliance Mode support explicitly enabled on the Inspection VPC attachment.*

*(Architecture note: AWS now also offers native Transit Gateway-attached AWS Network Firewall endpoints that eliminate the separate inspection VPC wrapper for newer AWS-native designs. We built the textbook 3-tier per-AZ Inspection VPC here because it remains the standard AWS SRA blueprint across banks that also chain third-party NGFWs such as Palo Alto VM-Series or Fortinet behind Gateway Load Balancer.)*

### Live Battle Scar #1: The AWS Network Firewall HOME_NET Trap (and Why AutoRepair Hid It)

During our live deployment, `rosa-h2` reported `State: ready` cleanly — because Lane 1 (the Hosted Control Plane) operates over VPC-local PrivateLink — yet `oc get nodes` stayed empty while ROSA HCP's Machine Health Check (AutoRepair) quietly terminated and replaced six m5.xlarge worker instances in a loop, firing Red Hat's automated *Worker node automatically replaced* service notification.

Checking the centralized CloudWatch alert log (`/aws/network-firewall/rosa-h2-alerts`) immediately exposed the root cause: AWS Network Firewall was dropping `quay.io`, `cdn03.quay.io`, `registry.redhat.io`, and `console.redhat.com` with `aws:drop_established` even though all four domains sat inside our allowlist.

In AWS Network Firewall, stateful domain list rule groups (`rules_source_list`) default their internal `$HOME_NET` source variable strictly to the **CIDR of the Inspection VPC (10.10.0.0/16)**. Because worker packets arrived across TGW from our Spoke Workload VPC (10.0.0.0/16), the firewall treated them as outside `$HOME_NET`, skipped the domain allowlist, and hit our default `aws:drop_established` action. Explicitly overriding `HOME_NET` with both CIDRs fixed the issue in 1 second, and both Multi-AZ workers joined Ready under 2 minutes later:

```hcl
resource "aws_networkfirewall_rule_group" "egress_allowlist" {
  provider = aws.netops
  name     = "${var.cluster_name}-egress-allowlist"
  type     = "STATEFUL"
  capacity = 100

  rule_group {
    # Critical for TGW spoke inspection: include BOTH spoke and inspection VPC CIDRs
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

Here is the live NetOps Network Firewall allowlist showing `Source IPs: 10.10.0.0/16, 10.0.0.0/16` alongside all 9 allowlisted domains, followed by our live 3-lane verification from inside the zero-IGW Workload VPC:

![AWS Network Firewall Rule Group With HOME_NET Override and 9 Allowlisted Domains](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/04-h2-live-aws-network-firewall-allowlist.png)

*Figure 5: Live NetOps AWS Network Firewall domain allowlist (`rosa-h2-egress-allowlist`) showing `Source IPs: 10.10.0.0/16, 10.0.0.0/16` and all 9 approved Red Hat and Amazon Cognito domains.*

![Live 3-Lane Inspected Egress Proof and CloudWatch Drop Alert](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/02a-h2-live-firewall-deny-vs-allow-and-ecr.png)

*Figure 6: Live verification proving 0 IGWs, 0 NATs, and 11 active VPC Endpoints total on 10.0.0.0/16 (10 regional AWS service endpoints plus 1 ROSA HCP control-plane PrivateLink endpoint); Multi-AZ pods running from private ECR over PrivateLink; `https://example.com` dropped (`exit=28`) with a live CloudWatch ALERT JSON (`verdict: "drop"`); and allowlisted Amazon Cognito OIDC returning HTTP 200.*

### Live Battle Scar #2: Shared VPC Two-Sided IAM & Virgin Control Tower Member Accounts

Two additional cross-account traps surfaced when launching ROSA HCP into a fresh AWS Organizations member account (222222222222):

1. **Two-sided `sts:AssumeRole` on reusable `Installer-Role`:** While `rosa create operator-roles` attaches Shared VPC assume-role policies to the newly created operator roles, a pre-existing reusable `ManagedOpenShift-HCP-ROSA-Installer-Role` does not automatically receive permission to assume NetOps's Route 53 and VPC Endpoint roles. Both assume-role policies must be attached explicitly before `rosa create cluster` (and detached before `rosa delete operator-roles` during teardown to avoid IAM `DeleteConflict`).
2. **Missing ELB service-linked role in virgin accounts:** A freshly vended Control Tower workload account that has never created a load balancer fails `rosa create cluster` with `CLUSTERS-MGMT-400` until `aws iam create-service-linked-role --aws-service-name elasticloadbalancing.amazonaws.com` is run once.

Once those IAM prerequisites were in place, launching the private Shared-VPC, BYOK-encrypted, External-Auth ROSA HCP cluster came down to these core perimeter flags:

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

Passing **both** `--private` and `--default-ingress-private` guarantees that neither the OpenShift API nor the default Ingress router exposes a public endpoint inside the workload VPC.

---

## 4. Pillar 2: Separate NetOps Ingress DMZ VPC & End-to-End Encrypted Dual-Ingress

Regulated banking workloads rarely terminate internet traffic directly inside the application VPC. Instead, InfoSec owns a dedicated **Ingress DMZ VPC (10.20.0.0/16 in account 111111111111)** holding every public IP address, AWS WAFv2 WebACL, and public ACM certificate.

Inside the zero-IGW Workload VPC (222222222222), our application (`h2-banking-demo`, a threaded non-root UBI 9 server mounting OpenShift's automatic Service Serving Certificate on `/var/run/secrets/serving-cert`) sits behind two strictly internal **Network Load Balancers (NLBs)** — OpenShift's `router-default` and our internal `partner-tcp-gateway` Service (`externalTrafficPolicy: Local` with cross-zone load balancing and multi-AZ `podAntiAffinity`). Workload exposes both internal NLBs as **cross-account AWS PrivateLink Endpoint Services** granting access strictly to NetOps (111111111111):

![NetOps EC2 Load Balancers in Dedicated Ingress DMZ VPC](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/05a-h2-live-aws-dmz-vpc-alb-and-nlb.png)

*Figure 7: NetOps EC2 Console (111111111111) showing both public-facing edge load balancers (`rosa-h2-dmz-alb` and `rosa-h2-dmz-nlb`) active across 2 Availability Zones inside the dedicated 10.20.0.0/16 Ingress DMZ VPC — leaving 0 public load balancers in Workload (222222222222).*

### Path 1 — Public HTTP/HTTPS: WAFv2 + Public ALB → PrivateLink → Signed reencrypt Route → Pod TLS

For customer-facing banking web portals (`portal.h2.example-bank.com`), our NetOps public **Application Load Balancer (ALB)** attaches AWS WAFv2 (`AWSManagedRulesSQLiRuleSet` and `AWSManagedRulesCommonRuleSet`), terminates public TLS 1.3 with an ACM certificate, and forwards HTTPS traffic across PrivateLink into OpenShift's internal `router-default` NLB. Inside OpenShift, `Route/retail-web-portal` enforces `tls.termination: reencrypt` using a signed `portal.h2` leaf certificate and OpenShift's internal service CA (`openshift-service-ca/signing-cabundle`, key `ca-bundle.crt`), re-encrypting every request straight into pod HTTPS port 8443 — zero cleartext hops from browser to container:

![Live HTTP Reencrypt Route and WAFv2 HTTP 200 vs 403 Proof](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/05b-h2-live-dmz-http-reencrypt-waf-200-vs-403.png)

*Figure 8: Live external HTTPS wire proof against `portal.h2.example-bank.com` — clean GET requests return HTTP/2 200 with `"tls_pod": true`, while a SQL injection probe (`?id=1' OR '1'='1`) is dropped at the NetOps edge with HTTP/2 403 by AWS WAFv2 before touching PrivateLink or OpenShift.*

*Real-world ALB health-check nuance (Live Battle Scar):* AWS ELBv2 ALBs strictly cap `health_check.matcher` to HTTP codes 200-499, rejecting 503 at API validation. When an ALB probes an OpenShift `router-default` NLB over PrivateLink using the target ENI's IP as the HTTP `Host` header, HAProxy responds 503 because no Route matches a raw IP. While ALB fails open so valid `Host: portal.h2.example-bank.com` traffic still succeeds, fail-open only triggers when *all* targets are unhealthy — which disables automatic per-AZ unhealthy-target eviction.

For production HTTP-only workloads that want explicit green health checks and per-AZ failover without fail-open, we recommend pairing **Amazon CloudFront VPC Origins + WAF** directly with the private ingress NLB, or deploying the **AWS Load Balancer Operator** targeting OpenShift router pod IPs on `:1936/healthz`. Enterprises that permit self-service LBs inside workload accounts can also enforce WAFv2 policies centrally via AWS Firewall Manager, while single-VPC RAM teams must remember to tag public DMZ subnets with `kubernetes.io/role/elb=1`.

### Path 2 — Non-HTTP Partner TCP: /32-Locked Edge NLB (:22 SFTP + :9878 E2E FIX TLS)

Banking integration estates also carry non-HTTP partner protocols — SFTP batch file drops on TCP port 22 and FIX financial messaging over TLS on port 9878 — which cannot traverse an HTTP ALB or OpenShift HTTP Route. We exposed both through our NetOps public Edge NLB (`rosa-h2-dmz-nlb`) with its Security Group locked strictly to the partner's /32 CIDR (203.0.113.10/32, with zero 0.0.0.0/0 rules).

Port 22 forwards raw TCP passthrough straight to the SFTP listener (port 2222 inside the non-root pod). Port 9878 terminates the ACM certificate at the NetOps edge and forwards over a **TLS Target Group** (`protocol: TLS`), re-encrypting transit across PrivateLink into our pod's Service Serving Certificate on port 9878 — delivering end-to-end encryption on non-HTTP TCP as well:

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

![Live /32 Partner Edge NLB SFTP and End-to-End FIX TLS Proof](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/05c-h2-live-dmz-nlb-cidr-lock-sftp-and-e2e-fix-tls.png)

*Figure 9: Live external verification of the /32-locked NetOps Edge NLB (zero 0.0.0.0/0 rules) — raw TCP port 22 returning our SFTP gateway banner (`SSH-2.0-OpenSSH_9.6 Bank-SFTP-Gateway`) and port 9878 completing ACM-verified TLS — `Verify return code: 0 (ok)` — all the way into the TLS-enabled pod (`TLS_POD=1`).*

---

## 5. Pillar 3: Live Zero-Downtime BYOK KMS Rotation & Full External OIDC SSO

### Customer-Owned Keys (Origin: EXTERNAL) With Live On-Demand Rotation

Regulated banking policies often require encrypting Kubernetes etcd secrets using customer-owned key material generated outside AWS rather than AWS-generated keys. Because ROSA HCP's `--etcd-encryption-kms-arn` is immutable after cluster creation, many teams assume imported `Origin: EXTERNAL` keys cannot be rotated without rebuilding the cluster.

AWS KMS resolves that constraint natively: on symmetric `Origin: EXTERNAL` keys, teams import fresh 256-bit key material (`aws kms import-key-material --import-type NEW_KEY_MATERIAL`) and invoke `aws kms rotate-key-on-demand` while keeping the **exact same Key ID and ARN**. Older ciphertexts continue decrypting transparently against the `NON_CURRENT` material while new writes encrypt under the `CURRENT` material.

At cluster creation, we tagged our BYOK KMS key (`aws_kms_external_key`) with `red-hat=true` (required by `ROSAKMSProviderPolicy`) and attached a $0 Amazon EventBridge rule monitoring key eviction or expiration. We then verified live zero-downtime rotation on our running `rosa-h2` cluster:

1. Created a pre-rotation Kubernetes Secret (`bank-ledger-v1`) under key material v1 (`25631039...`).
2. Imported fresh 256-bit key material v2 (`a7310e5a...`) and executed `aws kms rotate-key-on-demand`.
3. Created a post-rotation Secret (`bank-ledger-v2`) and confirmed **both** `bank-ledger-v1` and `bank-ledger-v2` decrypted cleanly with **zero downtime** — while AWS KMS Console and CloudTrail (~$0.01 in KMS API calls) independently proved Red Hat's FIPS-140 `kms-provider` encrypting live under rotated key material v2 (`Decrypt` events likewise log whenever API servers unwrap DEKs on restart or cache expiry):

![Live Private ROSA HCP, Cert-Free Cognito OIDC, and BYOK v1-to-v2 Rotation](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/02b-h2-live-rosa-private-oidc-byok-rotation.png)

*Figure 10: Live terminal proof combining `rosa describe` (`Private: true`, `ExternalAuth: true`, `EtcdKMS: true`), cert-free Cognito OIDC `oc whoami`, `aws kms list-key-rotations` (`NON_CURRENT` v1 + `CURRENT ON_DEMAND` v2), and zero-downtime `bank-ledger-v1`/`v2` Secret continuity.*

![AWS KMS Console Showing Imported v1 and v2 Key Materials on Same Immutable ARN](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/03b-h2-live-aws-kms-byok-key-detail.png)

*Figure 11: Workload AWS KMS Console (222222222222) showing both imported key material versions (`a7310e5a... Current` and `25631039... Non current`) active on the same immutable BYOK KMS key (`d1ade6a7-...`, 24 of 25 on-demand rotations remaining).*

![AWS CloudTrail Event Record Showing Red Hat FIPS-140 kms-provider Encrypting With v2 Material](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/03-h2-live-aws-cloudtrail-byok-decrypt.png)

*Figure 12: Expanded AWS CloudTrail Event Record proving Red Hat's FIPS-140 Hosted Control Plane (`userAgent: ... Red Hat 1.22.12-3.el9_5 X:strictfipsruntime`, STS WebIdentity role `rosa-h2-kube-system-kms-provider`) executing `Encrypt` against our customer-owned BYOK key using the newly rotated v2 `keyMaterialId` (`a7310e5a...`).*

*Honest BYOK and FIPS audit caveats:*

- **HSM custody & KMS v2 DEK caching:** In production, the 256-bit key bytes originate inside redundant on-premises FIPS 140-3 Level 3 HSMs with automated re-import runbooks rather than `openssl rand 32`. Additionally, Kubernetes KMS v2 caches Data Encryption Keys in API-server memory, so disabling a KMS key stops new DEK wraps immediately and blocks reads once API servers restart or cache entries expire rather than invalidating cached in-memory secrets in milliseconds.
- **Control Plane vs. Worker FIPS scope:** The `X:strictfipsruntime` user agent in Figure 12 reflects Red Hat's Hosted Control Plane `kms-provider`. Banks mandating FIPS 140-3 mode across worker nodes as well pass `--fips` at `rosa create cluster` time.

### Full External OIDC SSO (CLI, Web Console, & Day-2 Operations)

Enabling `--external-auth-providers-enabled` removes OpenShift's built-in OAuth server and delegates authentication directly to an enterprise OIDC provider. Because our NetOps AWS Network Firewall allowlists `.amazoncognito.com` and `.amazonaws.com`, **Amazon Cognito OIDC works natively across both the CLI and the OpenShift Web Console** without deploying a separate Red Hat Build of Keycloak cluster.

To avoid a subtle false-positive test trap — where a break-glass kubeconfig's X.509 client certificate silently authenticates the user before Kubernetes ever inspects a `--token` JWT — we validated CLI login with a **strictly cert-free kubeconfig**, confirming `oc whoami` returned `platform-eng@example-bank.com` and `oc auth can-i get nodes` returned yes via the `cluster-admins` Cognito group binding. We then opened the private OpenShift Web Console via **AWS Systems Manager (SSM)** port-forwarding and authenticated live through Cognito Hosted UI:

![Private OpenShift Web Console Logged In via Amazon Cognito External OIDC SSO](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/h2/02c-h2-live-ocp-console-cognito-oidc-sso.png)

*Figure 13: Live private OpenShift 4.22.25 Web Console authenticated as `platform-eng@example-bank.com` via Amazon Cognito External OIDC SSO, displaying only the two private Shared-VPC Multi-AZ worker nodes (10.0.10.36 and 10.0.11.100) in Ready state.*

*Live Day-2 proof (Battle Scar #3):* Halfway through our lab afternoon — right at the ~3.5-hour mark — our Day-0 break-glass X.509 certificate expired on schedule (`Unauthorized`). Rather than minting a second emergency credential, our Phase B deployment script automatically requested a fresh Cognito OIDC JWT for `platform-eng@example-bank.com` and executed every Phase B `oc` operation under federated External OIDC — demonstrating that break-glass stays strictly for Day-0 bootstrap and emergencies while enterprise OIDC owns Day-2 operations.

---

## 6. Objective Evaluation Criteria & Banking Audit Scope Honesty

No single perimeter design fits every regulated institution. We evaluate three decision axes to match perimeter controls to a bank's regulatory bar without over-engineering or under-securing:

| Decision Axis | Option A (Standard / Norm) | Option B (High-Isolation Variant) | Where Each Pattern Fits Best |
| :--- | :--- | :--- | :--- |
| **Outbound Egress** | **Inspected Egress** (0-IGW VPC → TGW Appliance Mode + AWS Network Firewall FQDN Allowlist) | **Zero-Egress Enclave** (`--properties zero_egress:true` + internal mirror + private IdP) | **Inspected Egress** fits 80%+ of regulated banks using cloud IdPs (Entra ID, Okta, Cognito) or Red Hat registries; **Zero-Egress** fits disconnected/air-gapped enclaves with dedicated internal mirrors and private IdPs. |
| **etcd Key Custody** | **AWS KMS Customer Managed Key (CMK)** (AWS-generated, annual rotation) or **BYOK (`Origin: EXTERNAL`)** with on-demand rotation | **AWS CloudHSM** or **External Key Store (XKS)** | **CMK** fits standard compliance; **BYOK** (this lab) fits mandates requiring on-premises key generation and import; **AWS CloudHSM** (~$2.3K/month for 2-AZ HA) or **XKS** (adding cross-WAN availability coupling on etcd) fits mandates requiring dedicated hardware custody or forbidding key bytes from entering AWS KMS. |
| **Ingress Perimeter** | **Separate NetOps Ingress DMZ VPC** (WAFv2+ALB + /32 Edge NLB via cross-account PrivateLink) | **CloudFront VPC Origins + WAF** (HTTP only) or **Workload-account LBs + AWS Firewall Manager** | **Separate DMZ VPC** fits InfoSec policies mandating zero public IPs and zero IGWs in workload accounts across both HTTP and non-HTTP TCP; **CloudFront VPC Origins** simplifies pure HTTP portals cleanly. |

> **Beyond These Four Infrastructure Gates (Banking Audit Scope Honesty)**
> Clearing account separation, inspected egress/DMZ ingress, BYOK etcd encryption, and External OIDC closes **four foundational cloud-infrastructure audit gates** — not an entire banking security examination. Passing a full production banking audit still requires pairing this perimeter with:
> - **Immutable Audit & SIEM Retention:** Forwarding OpenShift audit logs, AWS CloudTrail, VPC Flow Logs, and AWS Network Firewall alerts into centralized SIEM / WORM storage.
> - **Runtime & Supply-Chain Security:** Enforcing image signing, CVE admission gates, and runtime anomaly detection such as **Red Hat Advanced Cluster Security (RHACS)**.
> - **Application Data-Plane Controls:** Database/S3 DLP scanning, short-lived application secrets rotation, and network segmentation (`NetworkPolicy`) between tenant namespaces.
> - **Governance & Resilience Drills:** Periodic IAM/RBAC access recertification, change-management approvals, and live cross-region Disaster Recovery failover drills (which we build and time end-to-end in Part 05).

---

## 7. Whiteboard Mental Model & Five-Point Production Checklist

The mental model we sketch for CISOs and AWS/Red Hat architecture review boards is **The 4-Gate AWS SRA Banking Perimeter**: **(1) Zero-IGW Shared VPC + TGW Appliance Mode Inspected Egress** → **(2) Separate NetOps DMZ VPC E2E-TLS Ingress via PrivateLink** → **(3) Live-Rotated `Origin: EXTERNAL` BYOK etcd Keys** → **(4) Federated External OIDC Across CLI & Console (with Auditable Break-Glass)**.

### Five-Point Regulated ROSA HCP Checklist

1. **Real account separation in AWS IAM Identity Center:** We keep Management/Payer (999999999999) out of daily SSO roles, assign NetOps (111111111111) ownership of all three VPCs and public edge controls, and hold Workload (222222222222) at 0 IGWs, 0 NATs, 0 public LBs, and 0 public IPs.
2. **Explicit `HOME_NET` override on centralized TGW + AWS Network Firewall domain lists:** Including both Spoke (10.0.0.0/16) and Inspection (10.10.0.0/16) VPC CIDRs alongside TGW Appliance Mode prevents worker registry pulls from entering silent AutoRepair loops.
3. **Cross-account Shared VPC IAM & virgin-account prerequisites upfront:** Attaching NetOps Route 53 and VPCE `AssumeRole` policies to reusable `ManagedOpenShift-HCP-ROSA-Installer-Role` and pre-creating `AWSServiceRoleForElasticLoadBalancing` in fresh Control Tower member accounts clears cluster bootstrap on Pass 1.
4. **End-to-end ingress encryption across PrivateLink:** Pairing NetOps WAFv2 + Public ALB with OpenShift `reencrypt` Routes (`tls_pod: true`), and locking non-HTTP TCP Edge NLBs strictly by partner /32 CIDR with ACM TLS re-encryption (`TLS` Target Group → pod Service Serving Certificate) eliminates cleartext DMZ hops.
5. **False-positive-free rotation and OIDC proof:** Testing live `ImportKeyMaterial` (`NEW_KEY_MATERIAL`) plus `RotateKeyOnDemand` on the immutable KMS ARN while verifying pre/post Secrets and CloudTrail `keyMaterialId`, alongside validating External OIDC CLI login with a strictly cert-free kubeconfig, proves every control on the wire.

For regulated clusters in your organization, has InfoSec standardized on centralized inspected firewall egress or strict zero-egress VPC endpoints — and which control created the most friction during approval?

---

*Series Navigation: [← Part 01: Designing Your ROSA HCP Baseline](https://dev.to/michlin0825/from-bare-metal-to-managed-cloud-without-starting-over-designing-your-rosa-hcp-baseline-pgo) · **Part 02 (You Are Here)** · Coming next in Part 03: Cutting cloud OpenShift compute bills by 40% — running hosted **Red Hat build of Karpenter (AutoNode)** side-by-side with Cluster Autoscaler during a live 50-pod burst and scaling idle pools to zero overnight.*

*Full Retina Edition & IaC Note: Read the [Full Retina Edition on GitHub Pages](https://michlin0825.github.io/showroom-to-bare-metal/track-h/h2-rosa-hcp-regulated-perimeter/) to zoom any diagram, AWS Console screenshot, or CloudTrail JSON cleanly. Key Terraform, `rosa` CLI, and Kubernetes Service snippets are shown inline above; full turnkey Track H automation bundles stay private for live peer and hiring-manager walkthroughs on request, while our permanent open-source declarative IaC showcase remains available in [manifests/lab-a1 through lab-a5](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests).*
