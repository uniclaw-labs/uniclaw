# UniClaw Desktop App

## macOS: Allow Unsigned App to Run


If you see a warning that the app "cannot be opened because it is from an unidentified developer" or "is damaged and can’t be opened," you need to remove the quarantine attribute. Run this command in your terminal (replace the path if needed):

```sh
xattr -dr com.apple.quarantine /Applications/UniClaw.app
```

Or, if you have the app elsewhere:

```sh
xattr -dr com.apple.quarantine /path/to/UniClaw.app
```

After running this, you should be able to open the app normally via Finder or the command line.

---

For more details, see the main project README or the [Apple support article](https://support.apple.com/en-us/HT202491).
