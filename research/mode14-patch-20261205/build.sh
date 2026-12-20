set -e
# JieLi pi32v2 toolchain (Linux build, run in WSL); override with JIELI_TOOLCHAIN=/path/to/pi32v2/bin
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
T=${JIELI_TOOLCHAIN:-$ROOT/tools/jieli-toolchain-linux/jieli-linux-toolchains-20260730.1/pi32v2/bin}
ADDR=${1:-0x1E2D100}
$T/clang -target pi32v2 -mcpu=r3 -Oz -ffreestanding -fno-builtin -c mode14.c -o mode14.o
$T/clang -target pi32v2 -mcpu=r3 -integrated-as -c stub.S -o stub.o
sed "s/BLOB_ADDR/$ADDR/" link.ld > link.gen.ld
$T/ld -T link.gen.ld -o mode14.elf stub.o mode14.o
$T/objcopy -O binary -j .text mode14.elf mode14.bin
$T/objdump -d mode14.elf
