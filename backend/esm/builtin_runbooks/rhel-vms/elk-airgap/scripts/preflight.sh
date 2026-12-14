#!/usr/bin/env bash
# preflight.sh - read-only checks before anything is installed. Run it on every VM, as root.
#
#   ./preflight.sh
#
# It finds this VM's role (Elasticsearch, Kibana or Logstash) from its IP in env.sh, then checks the
# OS, CPU, memory, disk, swap, time sync, /tmp, ports, and the package files for that role.
# It changes nothing. Exit code 0 = no FAIL (WARN lines are worth reading, but do not block).
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
require_role

step "This VM"
info "$(hostname) is $NODE_NAME, role $ROLE, IP $NODE_IP"
[ "$ROLE" = es ] && [ "$NODE_INDEX" -eq 0 ] && info "This is the FIRST Elasticsearch node: it starts the cluster"

step "Operating system"
. /etc/os-release 2>/dev/null
case "${ID:-}:${VERSION_ID%%.*}" in
  rhel:8 | rhel:9 | rhel:10 | rocky:8 | rocky:9 | almalinux:8 | almalinux:9 | ol:8 | ol:9 | centos:9)
    pass "${PRETTY_NAME:-unknown}" ;;
  *) warn "${PRETTY_NAME:-unknown OS}: not a RHEL 8/9 family release. Check Elastic's support matrix." ;;
esac
if [ "$(uname -m)" = x86_64 ]; then pass "x86_64"; else fail "Architecture $(uname -m): the packages in this runbook are x86_64"; fi
command -v systemctl >/dev/null && pass "systemd present" || fail "systemd not found"
for c in curl openssl ss findmnt timeout sha512sum rpm; do
  command -v "$c" >/dev/null || fail "Command '$c' is missing"
done
[ -n "$PY" ] && pass "python3 found ($PY): used to read JSON answers" || fail "No python3 or /usr/libexec/platform-python"

step "CPU, memory, disk"
cpus=$(nproc)
case $ROLE in es) min_ram=$MIN_RAM_GB_ES ;; kibana) min_ram=$MIN_RAM_GB_KIBANA ;; logstash) min_ram=$MIN_RAM_GB_LOGSTASH ;; esac
[ "$cpus" -ge "$MIN_CPU" ] && pass "$cpus CPUs" || warn "$cpus CPUs (env.sh asks for at least $MIN_CPU)"
ram=$(ram_gb)
[ "$ram" -ge "$min_ram" ] && pass "${ram} GB RAM" || warn "${ram} GB RAM (env.sh asks for at least $min_ram GB for $ROLE)"

case $ROLE in
  es)
    if [ -d "$ES_DATA_DIR" ]; then
      free=$(gb_free "$ES_DATA_DIR")
      [ "${free:-0}" -ge "$MIN_DISK_GB_ES" ] && pass "$ES_DATA_DIR: ${free} GB free" || warn "$ES_DATA_DIR: ${free:-?} GB free (env.sh asks for $MIN_DISK_GB_ES GB)"
      mnt=$(findmnt -no TARGET --target "$ES_DATA_DIR")
      info "$ES_DATA_DIR is on the filesystem mounted at $mnt"
      if ! dir_is_empty "$ES_DATA_DIR"; then
        warn "$ES_DATA_DIR is not empty. A node with old data can refuse to join, or join the wrong cluster."
      fi
    elif [ "$ES_DATA_DIR" = /var/lib/elasticsearch ]; then
      free=$(gb_free /var/lib)
      [ "${free:-0}" -ge "$MIN_DISK_GB_ES" ] && pass "/var/lib: ${free} GB free (data goes to $ES_DATA_DIR)" || warn "/var/lib: ${free:-?} GB free (env.sh asks for $MIN_DISK_GB_ES GB)"
    elif [ -d "$(dirname "$ES_DATA_DIR")" ]; then
      info "$ES_DATA_DIR does not exist yet: install-elasticsearch.sh creates it on $(findmnt -no TARGET --target "$(dirname "$ES_DATA_DIR")") ($(gb_free "$(dirname "$ES_DATA_DIR")") GB free)"
    else
      fail "$(dirname "$ES_DATA_DIR") does not exist. Mount the data disk first."
    fi
    if [ -n "$ES_SNAPSHOT_DIR" ]; then
      if [ -d "$ES_SNAPSHOT_DIR" ]; then
        pass "Snapshot folder $ES_SNAPSHOT_DIR exists ($(findmnt -no FSTYPE --target "$ES_SNAPSHOT_DIR"))"
      else
        fail "ES_SNAPSHOT_DIR $ES_SNAPSHOT_DIR does not exist. Mount the shared folder on all 3 nodes, or empty ES_SNAPSHOT_DIR."
      fi
    fi
    ;;
  logstash)
    need=$(( $(size_to_gb "$LS_QUEUE_MAX_BYTES") + 2 ))
    free=$(gb_free /var/lib)
    [ "${free:-0}" -ge "$need" ] && pass "/var/lib: ${free} GB free (queue needs ${LS_QUEUE_MAX_BYTES} + room)" || warn "/var/lib: ${free:-?} GB free; the disk queue needs about ${need} GB"
    ;;
  kibana)
    free=$(gb_free /var/lib)
    [ "${free:-0}" -ge 5 ] && pass "/var/lib: ${free} GB free" || warn "/var/lib: ${free:-?} GB free"
    ;;
esac

step "Kernel and system settings"
swap_kb=$(awk '/^SwapTotal:/ {print $2}' /proc/meminfo)
if [ "$ROLE" = es ]; then
  if [ "${swap_kb:-0}" -eq 0 ]; then pass "Swap is off"
  elif [ "$DISABLE_SWAP" = yes ]; then warn "Swap is on ($((swap_kb / 1024)) MB). prepare-os.sh turns it off."
  else warn "Swap is on and DISABLE_SWAP is not yes. Elastic recommends no swap on Elasticsearch nodes."; fi
  mmc=$(sysctl -n vm.max_map_count)
  if [ "$mmc" -ge 1048576 ]; then pass "vm.max_map_count = $mmc"
  else info "vm.max_map_count = $mmc now; prepare-os.sh sets 1048576 (Elastic's recommendation)"; fi
fi
if tmp_is_noexec; then
  if [ "$ROLE" = kibana ]; then pass "/tmp is noexec (fine for Kibana)"
  else warn "/tmp is mounted noexec. The install script points the Java temp folder elsewhere for you."; fi
else
  pass "/tmp allows exec"
fi
ntp=$(timedatectl show -p NTPSynchronized --value 2>/dev/null)
if [ "$ntp" = yes ]; then pass "Clock is synchronized (NTP)"
else warn "Clock is not NTP-synchronized. Certificates and logs need the 5 VMs to agree on the time: check chronyd and your internal NTP server."; fi
selinux=$(getenforce 2>/dev/null || echo unknown)
info "SELinux: $selinux (the Elastic RPMs work in Enforcing mode)"
if systemctl is-active -q firewalld; then
  info "firewalld is running (zone: ${FIREWALL_ZONE:-$(firewall-cmd --get-default-zone 2>/dev/null)}); prepare-os.sh opens the ports"
else
  info "firewalld is not running; make sure no other firewall blocks the ports"
fi
if getent hosts "$(hostname)" >/dev/null; then pass "Hostname $(hostname) resolves"; else warn "Hostname $(hostname) does not resolve (the scripts use IPs, but logs and tools are clearer when it does)"; fi

step "Ports on this VM"
case $ROLE in es) ports="9200 9300" ;; kibana) ports="5601" ;; logstash) ports="$LS_BEATS_PORT 9600 $LS_TEST_PORT" ;; esac
case $ROLE in es) svc=elasticsearch ;; *) svc=$ROLE ;; esac
for p in $ports; do
  if port_listening "$p"; then
    if systemctl is-active -q "$svc"; then info "Port $p is in use by $svc (already installed)"
    else fail "Port $p is already in use: $(ss -Hltnp "sport = :$p" | awk '{print $NF}' | head -1)"; fi
  else
    pass "Port $p is free"
  fi
done

step "Package files in $PKG_DIR"
case $ROLE in es) pkg=elasticsearch ;; *) pkg=$ROLE ;; esac
check_package "$pkg"
check_gpg_key_file
have=$(installed_version "$pkg")
if [ -z "$have" ]; then
  pass "$pkg is not installed yet"
elif [ "$have" = "$(pkg_version "$pkg")" ]; then
  info "$pkg $have is already installed (re-running an install script is safe)"
else
  warn "$pkg $have is installed. For a new version use upgrade.sh, not the install script."
fi

if [ "$ROLE" != es ]; then
  step "Cluster CA for $ROLE"
  if [ -r "$CERTS_DIR/http_ca.crt" ]; then pass "$CERTS_DIR/http_ca.crt is present"
  else info "No cluster CA here yet: the install script gets it from the cluster and asks you to confirm it"; fi
fi

summary
