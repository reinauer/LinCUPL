#pragma once

// Terminal commands of the direct-download Mac app.  The app carries an
// installer (Contents/Resources/install-command-line-tools.sh) that links
// its programs into ~/.local/bin.  At launch the app reads the PATH of the
// user's login shell and offers the installer when no cupl command is
// found there; the offer can be declined for good.

#include <QString>
#include <QStringList>

class QWidget;

namespace CommandLineTools {

enum class State {
    Available,       // a cupl command is on the shell's PATH
    NotOnPath,       // linked in the default folder, which is not on PATH
    NotInstalled,
};

// The installer of this app, or an empty string when the app has none
// (builds outside an app bundle, sandboxed editions, other systems).
QString installerPath();

// The default folder of the installer: ~/.local/bin.
QString defaultFolder(const QString &home);

// How the commands stand, from the directories of the shell's PATH and
// the home folder.
State stateFor(const QStringList &shellPath, const QString &home);

// The directories of PATH as printed after the marker line by the shell.
QStringList parseShellPath(const QString &output);

// Checks after launch and offers the installer when the commands are
// missing, unless the user asked never to be asked again.
void offerAtStartup(QWidget *parent);

// Runs the installer and reports the outcome (menu command).
void install(QWidget *parent);

} // namespace CommandLineTools
