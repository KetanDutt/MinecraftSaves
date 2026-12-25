# Safely Shrinking `.git` History (After Archiving)

Your `.git` folder is currently **~1.70 GB** because raw Minecraft `.mca` region files were committed on every save.

## Safe Steps
1. **Archive your current worlds first** using the dashboard (`Backup Now (.zip)`) or copy the world folders to an external drive / cloud storage.
2. **Upload the `.zip` archives** to GitHub Releases using `scripts/upload_release.ps1` (after running `gh auth login`):
   ```powershell
   .\scripts\upload_release.ps1 -ZipPath ".\backups\My New World__20261225-120000.zip"
   ```
3. **Optionally reset Git history to a lightweight metadata-only branch** (this rewrites history, so only do this once you have verified your backups!):
   ```powershell
   git checkout --orphan lightweight-main
   git rm -r --cached "My New World" "Old World (Gear Lost)"
   git add .gitignore .gitattributes README.md LICENSE nbt_analyzer.py server.py dashboard scripts backups/manifest.json
   git commit -m "Switch to lightweight backup dashboard + GitHub Releases"
   ```
4. **Replace `main` locally and run GC** (keep a copy of the old `.git` folder if you want to be extra safe):
   ```powershell
   git branch -D main
   git branch -m main
   git reflog expire --expire=now --all
   git gc --prune=now --aggressive
   ```
5. Only force-push (`git push --force-with-lease origin main`) once you're completely sure your backups are safe.
