#include "command_line_tools.h"

#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>
#include <QMessageBox>
#include <QPointer>
#include <QProcess>
#include <QPushButton>
#include <QSettings>
#include <QTimer>
#include <QWidget>

#include <functional>
#include <memory>

#ifdef Q_OS_UNIX
#include <pwd.h>
#include <unistd.h>
#endif

namespace CommandLineTools {
namespace {

const char *const kMarker = "__LINCUPL_PATH__";
const char *const kNeverAsk = "commandLineTools/neverAsk";
const char *const kShownFolder = "~/.local/bin";

QString homeFolder() { return QDir::homePath(); }

// The user's login shell: $SHELL, else the account's shell, else zsh.
QString loginShell() {
    QString shell = qEnvironmentVariable("SHELL");
#ifdef Q_OS_UNIX
    if (shell.isEmpty() || !QFileInfo(shell).isExecutable()) {
        const struct passwd *account = getpwuid(getuid());
        shell = account && account->pw_shell ? QString::fromLocal8Bit(account->pw_shell) : QString();
    }
#endif
    if (shell.isEmpty() || !QFileInfo(shell).isExecutable()) shell = QStringLiteral("/bin/zsh");
    return shell;
}

// An app started from the Finder does not see the PATH of Terminal, so
// ask an interactive login shell for it, as a new Terminal window would
// have it.  Calls done(false, {}) when the shell fails or takes too long.
void queryShellPath(QObject *context, std::function<void(bool, QStringList)> done) {
    auto *process = new QProcess(context);
    auto finished = std::make_shared<bool>(false);
    auto finish = [process, finished, done](bool ok, const QStringList &path) {
        if (*finished) return;
        *finished = true;
        process->deleteLater();
        done(ok, path);
    };
    process->setProgram(loginShell());
    process->setArguments({QStringLiteral("-i"), QStringLiteral("-l"), QStringLiteral("-c"),
                           QStringLiteral("echo %1; /usr/bin/printenv PATH").arg(QLatin1String(kMarker))});
    process->setStandardInputFile(QProcess::nullDevice());
    process->setWorkingDirectory(homeFolder());
    QObject::connect(process, &QProcess::finished, process, [process, finish](int, QProcess::ExitStatus status) {
        const QStringList path = parseShellPath(QString::fromLocal8Bit(process->readAllStandardOutput()));
        finish(status == QProcess::NormalExit && !path.isEmpty(), path);
    });
    QObject::connect(process, &QProcess::errorOccurred, process, [finish](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart) finish(false, {});
    });
    QTimer::singleShot(10000, process, [process, finish]() {
        process->kill();
        finish(false, {});
    });
    process->start();
}

QMessageBox *newBox(QWidget *parent, const QString &text, const QString &details) {
    auto *box = new QMessageBox(parent);
    box->setAttribute(Qt::WA_DeleteOnClose);
    box->setIcon(QMessageBox::Information);
    box->setWindowTitle(QStringLiteral("Command-Line Tools"));
    box->setText(text);
    box->setInformativeText(details);
    box->setTextInteractionFlags(Qt::TextSelectableByMouse);
    box->setWindowModality(Qt::WindowModal);
    return box;
}

QString pathAdvice() {
    return QStringLiteral(
        "To use them in Terminal, add this line to your shell configuration (~/.zshrc for zsh) "
        "and open a new Terminal window:\n\nexport PATH=\"$HOME/.local/bin:$PATH\"");
}

// The installed commands are not on PATH: say how to add the folder.
void showPathAdvice(QWidget *parent, bool offerNeverAsk) {
    QMessageBox *box = newBox(parent,
        QStringLiteral("The LinCUPL command-line tools are installed in %1, but your shell does not search that folder.")
            .arg(QLatin1String(kShownFolder)),
        pathAdvice());
    box->addButton(QMessageBox::Ok);
    QPushButton *never = offerNeverAsk ? box->addButton(QStringLiteral("Don't Show Again"), QMessageBox::RejectRole)
                                       : nullptr;
    QObject::connect(box, &QMessageBox::finished, box, [box, never]() {
        if (never && box->clickedButton() == never) QSettings().setValue(QLatin1String(kNeverAsk), true);
    });
    box->open();
}

void offerInstall(QWidget *parent) {
    QMessageBox *box = newBox(parent, QStringLiteral("Install the LinCUPL command-line tools?"),
        QStringLiteral("This links cupl, csim, the fitters and the JEDEC tools into %1 so that you can use them "
                       "in Terminal. Nothing else on your Mac changes. You can also install them later with "
                       "Install Command-Line Tools... in the LinCUPL menu.").arg(QLatin1String(kShownFolder)));
    QPushButton *installButton = box->addButton(QStringLiteral("Install"), QMessageBox::AcceptRole);
    QPushButton *notNow = box->addButton(QStringLiteral("Not Now"), QMessageBox::RejectRole);
    QPushButton *never = box->addButton(QStringLiteral("Don't Ask Again"), QMessageBox::DestructiveRole);
    box->setDefaultButton(installButton);
    box->setEscapeButton(notNow);
    QPointer<QWidget> owner(parent);
    QObject::connect(box, &QMessageBox::finished, box, [box, installButton, never, owner]() {
        if (box->clickedButton() == never) {
            QSettings().setValue(QLatin1String(kNeverAsk), true);
        } else if (box->clickedButton() == installButton && owner) {
            QTimer::singleShot(0, owner, [owner]() { install(owner); });
        }
    });
    box->open();
}

} // namespace

QString installerPath() {
#if defined(Q_OS_MACOS) && !defined(LINCUPL_APP_STORE)
    const QString path = QDir::cleanPath(QDir(QCoreApplication::applicationDirPath())
                                             .filePath(QStringLiteral("../Resources/install-command-line-tools.sh")));
    const QFileInfo info(path);
    if (info.isFile() && info.isExecutable()) return path;
#endif
    return QString();
}

QString defaultFolder(const QString &home) {
    return QDir(home).filePath(QStringLiteral(".local/bin"));
}

State stateFor(const QStringList &shellPath, const QString &home) {
    for (const QString &dir : shellPath) {
        if (!QDir::isAbsolutePath(dir)) continue;
        const QFileInfo cupl(QDir(dir).filePath(QStringLiteral("cupl")));
        if (cupl.isFile() && cupl.isExecutable()) return State::Available;
    }
    const QFileInfo linked(QDir(defaultFolder(home)).filePath(QStringLiteral("cupl")));
    if (linked.isFile() && linked.isExecutable()) return State::NotOnPath;
    return State::NotInstalled;
}

QStringList parseShellPath(const QString &output) {
    const QStringList lines = output.split(QLatin1Char('\n'));
    const int marker = lines.lastIndexOf(QLatin1String(kMarker));
    if (marker < 0 || marker + 1 >= lines.size()) return {};
    QStringList path;
    for (const QString &dir : lines.at(marker + 1).trimmed().split(QLatin1Char(':'), Qt::SkipEmptyParts))
        path << dir;
    return path;
}

void offerAtStartup(QWidget *parent) {
    if (installerPath().isEmpty() || QSettings().value(QLatin1String(kNeverAsk), false).toBool()) return;
    QPointer<QWidget> owner(parent);
    queryShellPath(parent, [owner](bool ok, const QStringList &path) {
        // Without the shell's PATH there is no telling; do not ask.
        if (!ok || !owner) return;
        switch (stateFor(path, homeFolder())) {
        case State::Available: break;
        case State::NotOnPath: showPathAdvice(owner, true); break;
        case State::NotInstalled: offerInstall(owner); break;
        }
    });
}

void install(QWidget *parent) {
    const QString installer = installerPath();
    if (installer.isEmpty()) return;
    QProcess process;
    process.setStandardInputFile(QProcess::nullDevice());
    process.start(installer, {defaultFolder(homeFolder())});
    const bool ran = process.waitForFinished(30000);
    if (!ran || process.exitStatus() != QProcess::NormalExit || process.exitCode() != 0) {
        QString reason = QString::fromLocal8Bit(process.readAllStandardError()).trimmed();
        if (reason.isEmpty()) reason = process.errorString();
        QMessageBox *box = newBox(parent, QStringLiteral("The command-line tools could not be installed."), reason);
        box->setIcon(QMessageBox::Warning);
        box->open();
        return;
    }
    QPointer<QWidget> owner(parent);
    queryShellPath(parent, [owner](bool ok, const QStringList &path) {
        if (!owner) return;
        if (ok && stateFor(path, homeFolder()) == State::NotOnPath) {
            showPathAdvice(owner, false);
            return;
        }
        // On PATH, or the shell could not tell: then add the advice as a hint.
        QString details = QStringLiteral("Open a new Terminal window to use them. They run the programs inside "
                                         "this app, so keep LinCUPL where it is now.");
        if (!ok) details += QStringLiteral("\n\nIf Terminal does not find them: ") + pathAdvice();
        QMessageBox *box = newBox(owner,
            QStringLiteral("The LinCUPL command-line tools are installed in %1.").arg(QLatin1String(kShownFolder)),
            details);
        box->addButton(QMessageBox::Ok);
        box->open();
    });
}

} // namespace CommandLineTools
