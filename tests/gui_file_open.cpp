// SPDX-License-Identifier: BSD-2-Clause
#include "../src/gui/common/file_open.h"
#include <QCoreApplication>
#include <QUrl>

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    FileOpenHandler files(&app);
    QStringList opened;
    QFileOpenEvent early(QStringLiteral("/tmp/First project.pld"));
    QCoreApplication::sendEvent(&app, &early);
    files.setHandler([&opened](const QString &path) { opened.append(path); });
    QFileOpenEvent later(QStringLiteral("/tmp/Second project.si"));
    QCoreApplication::sendEvent(&app, &later);
    QFileOpenEvent remote(QUrl(QStringLiteral("https://example.invalid/project.pld")));
    QCoreApplication::sendEvent(&app, &remote);
    return opened == QStringList{QStringLiteral("/tmp/First project.pld"),
                                 QStringLiteral("/tmp/Second project.si")} ? 0 : 1;
}
