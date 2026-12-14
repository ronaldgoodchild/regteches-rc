# Privacy policy: REGTeches RC

Applies to REGTeches RC, the remote connection manager by Ronald Goodchild / REGTeches. Last updated: December 13, 2026.

**In short:** the program keeps your servers and logins on your own computer, encrypts the saved passwords, and sends nothing to us.

## What it stores, and why

| Data | Why | File |
|---|---|---|
| Servers: names, addresses, ports, usernames, notes, RustDesk IDs, and saved passwords and authenticator secrets | To connect to them | `hosts.json` |
| Reusable logins and proxies | To use one login for several servers | `identities.json`, `proxies.json` |
| Fingerprints of servers you trust | To warn you if a server changes | `known_hosts` |
| Drive letters and the logins for them | To map your drives again | the `drives` folder |
| Saved commands, login scripts, notes, workspaces, settings and colours | To keep your setup | `snippets.json`, `notes.json`, `workspaces.json` and other `.json` files |
| Commands you typed in a terminal (the last 500) | To offer them again. Can be switched off and cleared | `history.json` |
| Event log: what the program did and when, with server names and errors | To find out what went wrong | `rc.log` |
| Terminal logs, terminal recordings and packet captures, only if you start them | You asked for them | the `logs` and `recordings` folders, or the file you choose |

**Where:** next to `RC.exe`, or in the data folder that Setup made. SSH keys that RC makes are in the `.ssh` folder of your Windows account.

## What it sends, and where

- **The servers, shares and storage services you add:** your login, what you type, and the files you copy.
- **Other programs you start from RC,** such as Windows Remote Desktop, RustDesk, your web browser and rclone, get the address and, where needed, the login.
- **Backup and sync:** only to the file or folder you choose. If that folder belongs to a cloud service, the service receives the encrypted file.
- **Help > Manual** opens a page on GitHub in your browser.

## How it is protected

- **Saved passwords and authenticator secrets are encrypted** with Windows data protection. They can be read only under your Windows account on your PC, but any program you run under that account could ask Windows to open them.
- **Everything else is readable text:** server names, addresses, usernames, notes, saved commands, login scripts, history and logs. Do not put passwords in notes, saved commands or scripts.
- Logs, recordings and packet captures can contain secrets, because they hold whatever was on the screen or network.
- **Backup and sync files are encrypted** with the password you choose (AES-256). Nobody can recover that password.
- For Remote Desktop, RC places the login in Windows Credential Manager for the current Windows session. For a drive that reconnects by itself, Windows keeps the login in Credential Manager.
- RC tries not to remember lines typed at a password prompt. This is not a guarantee.
- Telnet and plain FTP send your login unencrypted. Use SSH, SFTP or FTPS where you can.

## How long it is kept, and how to delete it

Everything stays until you delete it. The event log replaces its oldest part at about 2 MB. After a deletion, sync keeps a small marker for 90 days so your other PCs delete the item too.

To delete everything: disconnect your drives in RC, close it, then delete the data files and folders named above. Also check Windows Credential Manager for logins of your servers, the `.ssh` folder for keys named `rc_homelab_`, and any backup, sync or capture files you saved elsewhere. Removing the program may leave the data folder in place.

## Who receives data

REGTeches and Ronald Goodchild receive nothing. The program has no telemetry, no advertising, no account with us and no server of ours. Data leaves your computer only for the connections listed above, which you set up or start yourself. The companies behind those services handle what they receive under their own privacy policies.

Downloading from GitHub, winget or Scoop is covered by the privacy policies of those services.

## Your consent and choices

Everything stored is something you typed in, or the result of a task you started or switched on. Every field for logins and alerts is optional. You can clear it, switch the feature off, or delete the files at any time.

## Other people's data

If you enter someone else's details, such as a phone number for alerts, make sure they agree to it.

## Changes and contact

Changes to this policy are made in this file; its history on GitHub shows every version. Questions: open an issue in this repository. To report a security problem, use "Report a vulnerability" on the Security tab. Please do not put passwords or private addresses in an issue.
