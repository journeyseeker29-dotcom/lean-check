"""Measurement only (a fresh GitHub runner, no secret, no AI): what fills the disk of a machine before any work,
what can go, and how a packed (btrfs) folder gives room back. Prints numbers and names of system folders only."""
import os, subprocess, time

def sh(cmd, limit=600):
    t = time.time()
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=limit)
    out = (r.stdout + r.stderr).rstrip()
    print(f"$ {cmd}\n{out}\n  [exit {r.returncode}, {time.time() - t:.1f} s]", flush=True)
    return out

def free():
    return int(subprocess.run(["bash", "-c", "df --output=avail -m / | tail -1"], capture_output=True, text=True).stdout)

print("== machine"); sh("nproc; free -m; swapon --show; df -h -x tmpfs -x devtmpfs; lsblk -o NAME,SIZE,TYPE,MOUNTPOINT | grep -v loop; findmnt -no SOURCE,FSTYPE,OPTIONS /; ls -la /mnt | head -20")
print("== biggest folders of the root disk (MB, depth 3)")
sh("sudo du -xm --max-depth=3 / 2>/dev/null | sort -rn | awk '$1>250' | head -150", 900)
print("== deeper: /opt/hostedtoolcache, /usr/local, /usr/share, /usr/lib, /opt, /var/lib")
sh("sudo du -xm --max-depth=2 /opt/hostedtoolcache /usr/local/lib /usr/local/share /usr/local/bin /var/lib/docker /home 2>/dev/null | sort -rn | awk '$1>150' | head -80", 600)
sh("docker image ls 2>&1 | head -20; which node npm python3 git gh jq curl uv pipx 2>&1; node --version; python3 --version; ls /usr/local/bin | head -80")
print("== what the worker machine deletes today, timed")
f0 = free(); sh("sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /opt/hostedtoolcache/CodeQL /usr/local/share/boost", 900); f1 = free()
print(f"free before {f0} MB, after {f1} MB, gained {f1 - f0} MB", flush=True)
print("== further candidates, one by one, timed")
for d in ["/usr/local/.ghcup", "/usr/share/swift", "/opt/hostedtoolcache/go", "/opt/hostedtoolcache/PyPy", "/opt/hostedtoolcache/Ruby", "/opt/hostedtoolcache/Java_Temurin-Hotspot_jdk",
          "/opt/hostedtoolcache/Python", "/opt/hostedtoolcache/node", "/usr/lib/jvm", "/usr/share/miniconda", "/opt/microsoft", "/opt/google", "/usr/lib/google-cloud-sdk", "/opt/az",
          "/usr/local/aws-cli", "/usr/local/aws-sam-cli", "/usr/local/julia*", "/usr/local/share/powershell", "/usr/local/share/chromium", "/usr/lib/firefox", "/usr/lib/llvm-*",
          "/home/linuxbrew", "/opt/pipx", "/usr/share/gradle*", "/usr/share/kotlinc", "/usr/share/sbt", "/usr/local/share/vcpkg", "/usr/local/lib/R", "/usr/lib/mono", "/usr/share/az_*",
          "/opt/actionarchivecache", "/opt/runner-cache", "/usr/local/share/chromedriver*", "/usr/local/share/edge_driver", "/usr/local/share/gecko_driver", "/usr/lib/heroku", "/usr/local/n",
          "/usr/local/sqlpackage", "/usr/lib/php", "/usr/lib/postgresql", "/var/lib/mysql", "/var/lib/docker", "/var/lib/snapd", "/snap", "/var/cache/apt", "/var/lib/apt/lists"]:
    a = free(); t = time.time()
    subprocess.run(["bash", "-c", f"sudo rm -rf {d}"], capture_output=True, timeout=900)
    b = free()
    if b - a > 20: print(f"  {d}: {b - a} MB in {time.time() - t:.1f} s", flush=True)
print(f"free now {free()} MB (all candidates gone: {free() - f1} MB more than today)", flush=True)
sh("which node npm python3 git gh jq curl 2>&1; node --version; python3 --version; gh --version | head -1")
print("== a packed folder as on the worker machine: how room comes back")
sh("command -v mkfs.btrfs || sudo apt-get install -y -q btrfs-progs >/dev/null 2>&1; sudo truncate -s 200G /tc.btrfs && sudo mkfs.btrfs -q -m single -d single /tc.btrfs && "
   "l=$(sudo losetup -f --show --direct-io=on /tc.btrfs) && mkdir -p $HOME/pk && sudo mount -t btrfs -o compress-force=zstd:1,noatime,discard=async $l $HOME/pk && sudo chown $(id -u):$(id -g) $HOME/pk && findmnt $HOME/pk")
a = free()
# stand-in data that packs about as build files do (factor 0.36): one third random, two thirds zeros, in 40 MB files
sh("mkdir -p $HOME/pk/a $HOME/pk/b; for i in $(seq 1 150); do { head -c 14M /dev/urandom; head -c 26M /dev/zero; } > $HOME/pk/a/f$i; done; for i in $(seq 1 150); do { head -c 14M /dev/urandom; head -c 26M /dev/zero; } > $HOME/pk/b/f$i; done; sync; "
   "df -m $HOME/pk | tail -1; sudo du -m /tc.btrfs; du -sm $HOME/pk/a")
b = free(); print(f"12000 MB written: root disk free {a} -> {b} MB (took {a - b})", flush=True)
sh("rm -rf $HOME/pk/a; sync")
for i in range(8):
    print(f"  {i * 5} s after rm (no trim): free {free()} MB", flush=True); time.sleep(5)
sh("sudo btrfs filesystem sync $HOME/pk; sudo fstrim -v $HOME/pk")
for i in range(4):
    print(f"  {i * 5} s after trim: free {free()} MB", flush=True); time.sleep(5)
sh("rm -rf $HOME/pk/b; sudo btrfs filesystem sync $HOME/pk; sudo fstrim -v $HOME/pk; sleep 5; df -m $HOME/pk | tail -1; sudo du -m /tc.btrfs")
print(f"after removing everything and a trim: free {free()} MB", flush=True)
print("== can the packed folder be limited in size, and grown while in use")
sh("sudo btrfs filesystem resize 20G $HOME/pk; df -m $HOME/pk | tail -1; for i in $(seq 1 30); do { head -c 14M /dev/urandom; head -c 26M /dev/zero; } > $HOME/pk/g$i; done; sync; df -m $HOME/pk | tail -1; "
   "sudo btrfs filesystem resize +10G $HOME/pk; df -m $HOME/pk | tail -1; sudo btrfs filesystem resize 15G $HOME/pk; df -m $HOME/pk | tail -1; sudo btrfs filesystem usage -m $HOME/pk | head -12")
print("== pressure files and what a status line could read")
sh("cat /proc/pressure/memory /proc/pressure/io /proc/pressure/cpu; pgrep -a Runner | cut -c1-80; for p in $(pgrep Runner); do grep -E 'VmRSS|VmSwap' /proc/$p/status | tr '\\n' ' '; cat /proc/$p/oom_score_adj; done; cat /proc/sys/vm/swappiness; systemctl is-active systemd-oomd; cat /sys/fs/cgroup/system.slice/*runner*/memory.min 2>/dev/null | head -3; systemctl list-units --type=service 2>/dev/null | grep -i -E 'runner|actions|hosted' | head")
print("measurement ended")
