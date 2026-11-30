# etl (Part A, Rahil)

Spark batch jobs that build the silver and gold tables in [contracts/README.md](../contracts/README.md), plus the bar-heavy and quieter zone table. The jobs run on the Spark cluster in `compose/spark-kafka.yml`, six months at a time, lined up with quarters.

- `cluster_smoke_test.py` checks that the cluster works end to end (see [compose/README.md](../compose/README.md)).
- The batch job comes in branch `a/batch-job`.
