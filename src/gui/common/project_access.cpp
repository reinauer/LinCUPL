// SPDX-License-Identifier: BSD-2-Clause
#include "project_access.h"
#include <QDir>
#include <QFileDialog>
#include <QSaveFile>

namespace ProjectAccess {
bool openEditor(const QString &) { return false; }
void selectedSaveFile(const QString &) {}
bool writeFile(const QString &file, const QByteArray &contents, QString *error) {
    QSaveFile output(file);
    if (!output.open(QIODevice::WriteOnly) || output.write(contents) != contents.size() || !output.commit()) {
        if (error) *error = output.errorString();
        return false;
    }
    return true;
}
void initialize() {}
void shutdown() {}
bool enabled() { return false; }
bool ensureDirectory(const QString &, QWidget *, QString *, bool, bool) { return true; }
bool ensureFile(const QString &, QWidget *, QString *, bool, bool) { return true; }
QString chooseDirectory(QWidget *parent, const QString &initial) {
    return QFileDialog::getExistingDirectory(parent, QStringLiteral("Open Project Folder"), initial);
}
bool prepareChild(QProcessEnvironment &, QString *) { return true; }
}
