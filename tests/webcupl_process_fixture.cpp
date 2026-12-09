// SPDX-License-Identifier: BSD-2-Clause
#include <QCoreApplication>
#include <QFile>
#include <QProcess>
#include <QThread>
#include <csignal>

static bool write(const QString &path, const QByteArray &contents) {
    QFile file(path);
    return file.open(QIODevice::WriteOnly) && file.write(contents) == contents.size();
}

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    const auto arguments = app.arguments();
    if (arguments.last().endsWith("fresh.pld"))
        return write("fresh.jed", "fresh build result") ? 0 : 1;

    // Only the server's process-tree cleanup should stop these helpers.
    std::signal(SIGINT, SIG_IGN);
    std::signal(SIGTERM, SIG_IGN);
#ifdef Q_OS_WIN
    std::signal(SIGBREAK, SIG_IGN);
#endif
    const QString role = arguments.contains("--grandchild") ? "grandchild"
                         : arguments.contains("--child") ? "child" : "compiler";
    QProcess descendant;
    if (role != "grandchild") {
        descendant.start(app.applicationFilePath(),
                         {role == "compiler" ? "--child" : "--grandchild"});
        if (!descendant.waitForStarted(5000))
            return 1;
    }
    if (!write(role + ".started", QByteArray::number(app.applicationPid())))
        return 1;
    while (!QFile::exists("release"))
        QThread::msleep(20);
    if (!write(role + ".jed", "cancelled process survived") ||
        !write("fresh.jed", "cancelled process overwrote the next build"))
        return 1;
    while (true)
        QThread::msleep(100);
}
