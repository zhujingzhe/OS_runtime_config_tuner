cd /home/zjz/runtime_config && python3 scripts/run_boot_sparse_sampler.py \
  --trials 500 \
  --sampling-strategy random \
  --evaluator micro \
  --baseline-file data/experiments/default/default.micro.json \
  --no-require-explicit \
  --allow-unknown-explicit \
  --allow-needs-search-confirmation \
  --max-risk high