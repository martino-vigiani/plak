#!/bin/bash
# Un solo lavoro pesante alla volta, con pochi core e priorità bassa: il Mac resta libero per chi lo usa.
# uso: scripts/heavy.sh <comando...>      (HEAVY_THREADS=n per cambiare, massimo 3 durante lo sviluppo)
T=${HEAVY_THREADS:-3}; [ "$T" -gt 3 ] && T=3
export OMP_NUM_THREADS=$T OPENBLAS_NUM_THREADS=$T MKL_NUM_THREADS=$T VECLIB_MAXIMUM_THREADS=$T \
  NUMEXPR_NUM_THREADS=$T NUMBA_NUM_THREADS=$T RAYON_NUM_THREADS=$T ORT_NUM_THREADS=$T \
  CARGO_BUILD_JOBS=$T RUST_TEST_THREADS=$T UV_CONCURRENT_BUILDS=1 UV_CONCURRENT_INSTALLS=2 \
  TOKENIZERS_PARALLELISM=false PLAK_THREADS=$T
exec /usr/bin/lockf -k /tmp/plak-heavy.lock /usr/sbin/taskpolicy -c utility /usr/bin/nice -n 10 "$@"
