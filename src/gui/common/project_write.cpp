// SPDX-License-Identifier: BSD-2-Clause
#include "project_access.h"
#include <QSaveFile>

namespace ProjectAccess {
bool writeFile(const QString &file, const QByteArray &contents, QString *error) {
    QSaveFile output(file);
    if (!output.open(QIODevice::WriteOnly) || output.write(contents) != contents.size() || !output.commit()) {
        if (error) *error = output.errorString();
        return false;
    }
    return true;
}
}
