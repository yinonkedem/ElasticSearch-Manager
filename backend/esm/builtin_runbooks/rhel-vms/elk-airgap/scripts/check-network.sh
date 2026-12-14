#!/usr/bin/env bash
# check-network.sh - can this VM reach the ports it needs? Run it on every VM (root not needed).
#
#   ./check-network.sh                 every connection this VM's role needs (from env.sh)
#   ./check-network.sh --all           every port of every VM: run it from the jump host or an admin PC
#   ./check-network.sh HOST:PORT ...   just these, for example from a Beats sender: 10.0.0.31:5044
#   add --strict to require that something LISTENS (use it after the install)
#
# Each answer tells you where a problem is:
#   OPEN     something listens: path and service are fine
#   REFUSED  the VM answered but nothing listens yet: the network path and its firewall are fine
#            (normal before the install)
#   NOROUTE  rejected: usually firewalld on the target, the port is not open there (prepare-os.sh)
#   TIMEOUT  no answer: a network firewall between the VMs drops it, or the VM is down
set -uo pipefail
. "$(dirname "$0")/lib.sh"

strict=no all=no targets=()
for a in "$@"; do
  case $a in
    --strict) strict=yes ;;
    --all) all=yes ;;
    -h | --help) sed -n '2,15p' "$0"; exit 0 ;;
    *:*) targets+=("$a") ;;
    *) die "Unknown argument: $a" ;;
  esac
done

if [ ${#targets[@]} -eq 0 ]; then
  load_env
  if [ "$all" = yes ]; then
    step "Every port of every VM (from $(hostname))"
    for ip in "${ES_IPS[@]}"; do targets+=("$ip:9200" "$ip:9300"); done
    targets+=("$KIBANA_IP:5601" "$LOGSTASH_IP:$LS_BEATS_PORT")
  else
    require_role
    step "What $NODE_NAME ($ROLE) must reach"
    case $ROLE in
      es)
        for i in "${!ES_IPS[@]}"; do
          [ "$i" -eq "$NODE_INDEX" ] && continue
          targets+=("${ES_IPS[$i]}:9300")
          [ "$NODE_INDEX" -ne 0 ] && [ "$i" -eq 0 ] && targets+=("${ES_IPS[0]}:9200")   # enrollment goes to node 1
        done
        ;;
      kibana | logstash)
        for ip in "${ES_IPS[@]}"; do targets+=("$ip:9200"); done
        ;;
    esac
  fi
fi

blocked=0
for t in "${targets[@]}"; do
  host=${t%:*} port=${t##*:}
  r=$(tcp_probe "$host" "$port" 3)
  case $r in
    open) pass "$(printf '%-22s OPEN' "$t")" ;;
    refused)
      if [ "$strict" = yes ]; then fail "$(printf '%-22s REFUSED: nothing listens; is the service running?' "$t")"
      else pass "$(printf '%-22s REFUSED: reachable, nothing listens yet (fine before the install)' "$t")"; fi ;;
    noroute | timeout)
      if [ "$all" = yes ] && [ "$port" = 9300 ]; then
        info "$(printf '%-22s %s (expected: 9300 is open only between the Elasticsearch nodes)' "$t" "${r^^}")"
      elif [ "$r" = noroute ]; then
        fail "$(printf '%-22s NOROUTE: rejected; open the port on %s (prepare-os.sh) or check routing' "$t" "$host")"; blocked=1
      else
        fail "$(printf '%-22s TIMEOUT: no answer; a network firewall drops it, or the VM is down' "$t")"; blocked=1
      fi ;;
    dns) fail "$(printf '%-22s DNS: the name does not resolve' "$t")" ;;
    *) fail "$(printf '%-22s ERROR: could not test' "$t")" ;;
  esac
done

summary; rc=$?
[ $blocked -eq 0 ] || echo "Blocked paths: check firewalld on the target VM (prepare-os.sh), then ask the network team."
exit $rc
