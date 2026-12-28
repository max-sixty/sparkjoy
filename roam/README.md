# sparkjoy for Pi Roam

Lets the model decide when to compact. At the end of a turn, and before an idle
session's prompt cache expires, sparkjoy asks the session's own model whether to
compact, and compacts if it says to.

```bash
pi-roam plugin install npm:@max-sixty/sparkjoy
```

The Pi Roam apps don't install from npm yet. To install sparkjoy in an app, fetch
the package and add its folder, with this command or **Add plugin** on the Plugins
page:

```bash
npm install --prefix ~/.config/sparkjoy @max-sixty/sparkjoy
pi-roam plugin install ~/.config/sparkjoy/node_modules/@max-sixty/sparkjoy
```

Each verdict appears in the chat with its reason, and the model never sees it.
[sparkjoy's README](https://github.com/max-sixty/sparkjoy#readme) explains how it
decides.

Open **sparkjoy** in Settings to change its mode:

- **On** compacts when the model says to.
- **Classify** shows each verdict without compacting.
- **Off** runs no checks.

The mode in Global applies everywhere. A project or session can override it, or
disable sparkjoy, for itself and everything in it.
