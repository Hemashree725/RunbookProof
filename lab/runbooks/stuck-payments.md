# Release stuck payments

Use this when customers say a payment has not moved for over 10 minutes.

## Step 1: Count the stuck payments

```bash
./opsctl sql "SELECT COUNT(*) FROM payments WHERE status='STUCK'"
```
Expect: `^3$`

## Step 2: Send them back to the queue

```bash
./opsctl queue requeue --status STUCK
```
Expect: `requeued 3`

## Step 3: Check that the payments are queued

```bash
./opsctl sql "SELECT COUNT(*) FROM payments WHERE status='QUEUED'"
```
Expect: `^3$`
