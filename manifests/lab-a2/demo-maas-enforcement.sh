#!/usr/bin/env bash
# Lab A2 — Live Multi-Tenant x Multi-Model MaaS Enforcement Proof (Verified TLS, Zero Key Echo)
# Usage: set -a; source ~/homelab/ai/maas-keys.env; set +a; ./demo-maas-enforcement.sh
set -euo pipefail

: "${FREE_KEY:?Set FREE_KEY from ~/homelab/ai/maas-keys.env first}"
: "${GOLD_KEY:?Set GOLD_KEY from ~/homelab/ai/maas-keys.env first}"

MAAS="${MAAS_URL:-https://maas.apps.ai.lab.local/v1/chat/completions}"
CA_BUNDLE="${CA_BUNDLE:-/tmp/ocp-a2-ingress-ca.crt}"
CT="Content-Type: application/json"
LOCAL_M="publishers/sr-a2-evalhub-maas/models/llama-32-3b-instruct"
CLOUD_M="nvidia-llama-33-70b"

if [ ! -s "$CA_BUNDLE" ]; then
  oc get cm default-ingress-cert -n openshift-config-managed -o json \
    | jq -r '.data["ca-bundle.crt"]' > "$CA_BUNDLE"
fi

Q_LOC="{\"model\":\"${LOCAL_M}\",\"max_tokens\":120,\"messages\":[{\"role\":\"user\",\"content\":\"Define Model-as-a-Service and list three reasons platform teams enforce per-tier token limits.\"}]}"
Q_CLD="{\"model\":\"${CLOUD_M}\",\"max_tokens\":1500,\"messages\":[{\"role\":\"user\",\"content\":\"Reply with exactly one sentence defining Model-as-a-Service.\"}]}"

call_maas() {
  local label="$1" key="$2" body="$3" show_content="${4:-0}"
  local tmp code txt
  tmp=$(mktemp)
  code=$(curl -sS --cacert "$CA_BUNDLE" -o "$tmp" -w "%{http_code}" \
    -H "$CT" -H "Authorization: Bearer $key" -d "$body" "$MAAS")
  echo ">>> $label  [HTTP $code]"
  if [ "$code" = "200" ]; then
    if [ "$show_content" = "1" ]; then
      jq -r '"    model=" + .model + " | finish=" + (.choices[0].finish_reason // "null") + " | tok(in=" + (.usage.prompt_tokens|tostring) + ", out=" + (.usage.completion_tokens|tostring) + ", tot=" + (.usage.total_tokens|tostring) + ")\n    content=" + ((.choices[0].message.content // "<null>") | gsub("\n"; " ") | .[0:72])' "$tmp"
    else
      jq -r '"    model=" + .model + " | finish=" + (.choices[0].finish_reason // "null") + " | tok(in=" + (.usage.prompt_tokens|tostring) + ", out=" + (.usage.completion_tokens|tostring) + ", tot=" + (.usage.total_tokens|tostring) + ")"' "$tmp"
    fi
  else
    txt=$(tr '\n' ' ' < "$tmp" | cut -c1-120)
    echo "    ${txt:-<empty body — rejected at Envoy/Authorino edge>}"
  fi
  rm -f "$tmp"
}

echo "=== MaaS Endpoint: $MAAS (TLS --cacert) ==="
call_maas "1. FREE -> Local 3B (Call #1, 100 tok/1m)" "$FREE_KEY" "$Q_LOC"
sleep 1
call_maas "2. FREE -> Local 3B (Call #2, +1s quota)"  "$FREE_KEY" "$Q_LOC"
call_maas "3. FREE -> External 120B (Unauthorized)"   "$FREE_KEY" "$Q_CLD"
call_maas "4. BAD KEY -> Any Model (Forged key)"      "sk-oai-invalid-test-key" "$Q_LOC"
call_maas "5. GOLD -> Local 3B (Same GPU, +1s)"       "$GOLD_KEY" "$Q_LOC"
call_maas "6. GOLD -> External 120B (NIM)"            "$GOLD_KEY" "$Q_CLD" 1
