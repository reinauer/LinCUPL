#include "line_endings.h"

namespace LineEndings {

QString native()
{
#ifdef Q_OS_WIN
    return QStringLiteral("\r\n");
#else
    return QStringLiteral("\n");
#endif
}

QString detect(const QByteArray &bytes)
{
    qsizetype crlf = 0, lf = 0, cr = 0;
    for (qsizetype i = 0; i < bytes.size(); ++i) {
        if (bytes.at(i) == '\r') {
            if (i + 1 < bytes.size() && bytes.at(i + 1) == '\n') {
                ++crlf;
                ++i;
            } else {
                ++cr;
            }
        } else if (bytes.at(i) == '\n') {
            ++lf;
        }
    }
    if (crlf == 0 && lf == 0 && cr == 0) {
        return native();
    }
    if (crlf >= lf && crlf >= cr) {
        return QStringLiteral("\r\n");
    }
    return lf >= cr ? QStringLiteral("\n") : QStringLiteral("\r");
}

QByteArray encode(const QString &text, const QString &ending)
{
    // text kept from the file may still hold its CRs
    QString out = text;
    out.replace(QLatin1String("\r\n"), QLatin1String("\n"));
    out.replace(QLatin1Char('\r'), QLatin1Char('\n'));
    if (ending != QLatin1String("\n")) {
        out.replace(QLatin1Char('\n'), ending);
    }
    return out.toLatin1();
}

} // namespace LineEndings
