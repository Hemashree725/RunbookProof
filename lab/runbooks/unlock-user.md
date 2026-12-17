# Unlock a user account

Use this when support confirms the user's identity. Example user: asha.

## Step 1: Confirm the account is locked

```bash
./opsctl sql "SELECT locked FROM users WHERE name='asha'"
```
Expect: `^1$`

## Step 2: Unlock the account

```bash
./opsctl user unlock asha
```
Expect: `asha`

## Step 3: Confirm the account is open

```bash
./opsctl sql "SELECT locked FROM users WHERE name='asha'"
```
Expect: `^0$`
