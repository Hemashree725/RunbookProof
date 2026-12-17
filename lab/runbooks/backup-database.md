# Back up the database

Run this before every release.

## Step 1: Write the backup

```bash
./opsctl backup create --out backups/release.db
```
Expect: `backup written`

## Step 2: Check the backup

```bash
./opsctl backup verify backups/release.db
```
Expect: `integrity ok\s+payments 6`
