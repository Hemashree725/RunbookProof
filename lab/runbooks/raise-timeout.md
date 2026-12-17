# Raise the gateway timeout

Use this when the payment gateway is slow.

## Step 1: Read the current value

```bash
./opsctl config get gateway.timeout_seconds
```
Expect: `^5$`

## Step 2: Set it to 30 seconds

```bash
./opsctl config set gateway.timeout_seconds 30
```

## Step 3: Confirm the new value

```bash
./opsctl config get gateway.timeout_seconds
```
Expect: `^30$`
