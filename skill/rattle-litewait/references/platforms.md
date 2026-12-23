# Setting up a machine for Rattle Litewait

Rattle's compiler is a static x86-64 Linux program built for CPUs with AVX2 (Intel Haswell from 2013 or newer,
AMD Ryzen or newer). Give the user these steps **one at a time**, and wait for each to work before the next.

## Linux (x86-64)

1. Check the CPU: `grep -m1 -o avx2 /proc/cpuinfo`. It must print `avx2`.
2. Install the bundle: `bash scripts/install.sh <bundle path or URL>`.
3. Put it on PATH: `bash scripts/install.sh --path-only`, then open a new terminal.
4. Run `rattle-litewait doctor`.

## Windows 10 or 11 (WSL2)

1. Open PowerShell as administrator and run `wsl --install -d Ubuntu`. Restart when it asks.
2. Open "Ubuntu" from the Start menu, and choose a user name and password.
3. Give WSL enough memory. In Windows, create the file `C:\Users\<you>\.wslconfig` with:
   ```
   [wsl2]
   memory=6GB
   swap=16GB
   ```
   Then run `wsl --shutdown` in PowerShell, and open Ubuntu again. (WSL2 gets only half of the RAM by default.)
4. For the memory cap, turn on systemd inside Ubuntu: `sudo sh -c 'printf "[boot]\nsystemd=true\n" >> /etc/wsl.conf'`,
   then `wsl --shutdown` again.
5. A file that you downloaded in Windows is at `/mnt/c/Users/<you>/Downloads/` in Ubuntu, not in `~/Downloads`. Put quotes around the path if it has spaces.
6. Inside Ubuntu, follow the Linux steps. Keep projects in the Linux home folder (`~/`), not under `/mnt/c/`, which
   is much slower.

Save proof files (`.antt`) with LF line endings. Rattle's proof checker refuses Windows ones (CRLF).

Don't use WSL1. It can't run this compiler properly.

## Mac with an Intel CPU

1. Install a Linux VM. The easiest way is Colima: `brew install colima`, then `colima start --cpu 4 --memory 6`,
   then `colima ssh`. UTM with an x86-64 Ubuntu image also works.
2. Inside the VM, follow the Linux steps.

## Mac with Apple Silicon (M1-M4): may not work

Rattle needs x86-64 with AVX2, and Apple's CPUs are ARM.

1. Make an Ubuntu VM with x86-64 translation (OrbStack, or Lima with Rosetta turned on).
2. Install the bundle and run `rattle-litewait doctor`. If it reports no AVX2, translation on this macOS version
   doesn't provide it, and the compiler won't run.
3. Fallback: a fully emulated x86-64 VM (UTM's "Emulate" mode, QEMU 7.2 or newer). It works but is very slow.
4. Otherwise, use Rattle Studio in a browser, which compiles on a server.

## CPUs without AVX2

No local option. Use Rattle Studio, or another machine.
