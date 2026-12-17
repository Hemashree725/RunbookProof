# Archive the old log

Use this when the disk alert fires.

## Step 1: Compress the old log

```bash
mkdir -p archive && gzip -c logs/app.log.1 > archive/old-log.gz
```

## Step 2: Check the compressed copy

```bash
gzip -dc archive/old-log.gz | wc -l
```
Expect: `180`

## Step 3: Empty the old log

```bash
cp config/empty.txt logs/app.log.1 && wc -c logs/app.log.1
```
Expect: `^\s*0 `
