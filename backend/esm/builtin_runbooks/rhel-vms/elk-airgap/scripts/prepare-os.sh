#!/usr/bin/env bash
# prepare-os.sh - make the OS changes each role needs. Run it on every VM, as root, after preflight.sh.
#
#   ./prepare-os.sh
#
# Elasticsearch nodes: open 9200 (everyone) and 9300 (only from the other Elasticsearch nodes),
#                      turn swap off (DISABLE_SWAP=yes), set vm.max_map_count=1048576.
# Kibana:              open 5601.
# Logstash:            open the Beats port (LS_BEATS_PORT, 5044).
# Safe to run again: it only changes what is not already as wanted.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
require_role

step "Firewall ($ROLE)"
if systemctl is-active -q firewalld; then
  zone=${FIREWALL_ZONE:-$(firewall-cmd --get-default-zone)}
  info "firewalld zone: $zone"
  open_port() {  # open_port PORT: everyone may connect
    if firewall-cmd -q --permanent --zone="$zone" --query-port="$1/tcp"; then pass "Port $1/tcp already open"
    else firewall-cmd -q --permanent --zone="$zone" --add-port="$1/tcp" && pass "Opened port $1/tcp"; fi
  }
  allow_from() {  # allow_from IP PORT: only this source may connect
    local rule="rule family=\"ipv4\" source address=\"$1\" port port=\"$2\" protocol=\"tcp\" accept"
    if firewall-cmd -q --permanent --zone="$zone" --query-rich-rule="$rule"; then pass "Port $2/tcp already open for $1"
    else firewall-cmd -q --permanent --zone="$zone" --add-rich-rule="$rule" && pass "Opened port $2/tcp for $1"; fi
  }
  case $ROLE in
    es)
      open_port 9200
      for i in "${!ES_IPS[@]}"; do
        [ "$i" -eq "$NODE_INDEX" ] || allow_from "${ES_IPS[$i]}" 9300
      done
      ;;
    kibana) open_port 5601 ;;
    logstash) open_port "$LS_BEATS_PORT" ;;
  esac
  firewall-cmd -q --reload && pass "firewalld reloaded"
else
  warn "firewalld is not running: nothing to open here. Make sure no other firewall blocks the ports."
fi

if [ "$ROLE" = es ]; then
  step "Swap"
  if [ "$DISABLE_SWAP" != yes ]; then
    info "DISABLE_SWAP is not yes: swap left as it is"
  else
    if [ "$(awk '/^SwapTotal:/ {print $2}' /proc/meminfo)" -gt 0 ]; then
      swapoff -a && pass "Swap turned off now (swapoff -a)"
    else
      pass "Swap is already off"
    fi
    if grep -Eq '^[^#].*[[:space:]]swap[[:space:]]' /etc/fstab; then
      cp -p /etc/fstab "/etc/fstab.bak-elk-airgap-$(date +%Y%m%d-%H%M%S)"
      sed -i -E 's/^([^#].*[[:space:]]swap[[:space:]].*)$/#elk-airgap# \1/' /etc/fstab
      pass "Swap lines in /etc/fstab commented out (stays off after reboot)"
    else
      pass "No active swap lines in /etc/fstab"
    fi
    if systemctl list-units --type=swap --no-legend 2>/dev/null | grep -q .; then
      warn "systemd still has swap units: $(systemctl list-units --type=swap --no-legend | awk '{print $1}' | tr '\n' ' ')"
    fi
  fi

  step "Kernel settings"
  # A file of this name in /etc/sysctl.d wins over the one the RPM installs in /usr/lib/sysctl.d
  want=$'# Written by elk-airgap prepare-os.sh (Elastic recommends 1048576 or higher)\nvm.max_map_count=1048576\nvm.swappiness=1'
  if [ "$(cat /etc/sysctl.d/elasticsearch.conf 2>/dev/null)" != "$want" ]; then
    printf '%s\n' "$want" >/etc/sysctl.d/elasticsearch.conf
    info "Wrote /etc/sysctl.d/elasticsearch.conf"
  fi
  systemctl restart systemd-sysctl
  mmc=$(sysctl -n vm.max_map_count)
  [ "$mmc" -ge 1048576 ] && pass "vm.max_map_count = $mmc" || fail "vm.max_map_count is still $mmc"

  if [ "$ES_DATA_DIR" != /var/lib/elasticsearch ] && [ ! -d "$ES_DATA_DIR" ]; then
    fail "ES_DATA_DIR $ES_DATA_DIR does not exist. Mount the data disk there; install-elasticsearch.sh sets the owner."
  fi
fi

summary; rc=$?
echo "Next: when prepare-os.sh has run on all 5 VMs, run ./check-network.sh on each of them."
exit $rc
