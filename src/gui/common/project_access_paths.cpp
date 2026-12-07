// SPDX-License-Identifier: BSD-2-Clause
#include "project_access.h"
#include <QDir>
#include <QFileInfo>

namespace ProjectAccess {
bool coversPath(const QString &resource, bool directory, const QString &path) {
    return containsPath(resource, path) && (directory || containsPath(path, resource));
}

bool containsPath(const QString &directory, const QString &path) {
    auto normalized = [](const QString &value) {
        QString path = QDir::cleanPath(QFileInfo(value).absoluteFilePath());
        QStringList missing;
        for (;;) {
            const QFileInfo info(path);
            const QString canonical = info.canonicalFilePath();
            if (!canonical.isEmpty()) {
                path = canonical;
                break;
            }
            const QString parent = info.absolutePath();
            if (parent == path) break;
            missing.prepend(info.fileName());
            path = parent;
        }
        for (const QString &part : missing) path = QDir(path).filePath(part);
        return QDir::cleanPath(path);
    };
    if (directory.isEmpty() || path.isEmpty()) return false;
    const QString root = normalized(directory);
    const QString item = normalized(path);
    return item == root || item.startsWith(root.endsWith(QLatin1Char('/'))
                                              ? root : root + QLatin1Char('/'));
}
}
