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

Turning the plugin off on the Plugins page turns sparkjoy off.
[sparkjoy's README](https://github.com/max-sixty/sparkjoy#readme) explains how it
decides.
