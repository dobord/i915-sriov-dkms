// SPDX-License-Identifier: MIT
#include <KPluginFactory>
#include <QFile>
#include <QHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSet>
#include <cmath>
#include <limits>
#include <time.h>
#include <systemstats/SensorContainer.h>
#include <systemstats/SensorObject.h>
#include <systemstats/SensorPlugin.h>
#include <systemstats/SensorProperty.h>

class IntelSriovPlugin : public KSysGuard::SensorPlugin
{
    Q_OBJECT
public:
    IntelSriovPlugin(QObject *parent, const QVariantList &args)
        : SensorPlugin(parent, args)
    {
        m_container = new KSysGuard::SensorContainer(
            QStringLiteral("intel_sriov"), QStringLiteral("Intel GPU — PF/VF"), this);
        auto object = new KSysGuard::SensorObject(
            QStringLiteral("bridge"), QStringLiteral("Источник телеметрии"), m_container);
        m_health = new KSysGuard::SensorProperty(
            QStringLiteral("status"), QStringLiteral("Связь с PF"), object);
        m_health->setVariantType(QVariant::String);
        m_health->setUnit(KSysGuard::UnitInvalid);
        QFile boot("/proc/sys/kernel/random/boot_id");
        if (boot.open(QIODevice::ReadOnly))
            m_boot = QString::fromUtf8(boot.readAll()).trimmed();
        update();
    }

    void update() override
    {
        QFile file(QStringLiteral("/run/intel-sriov-monitor/snapshot.json"));
        QJsonParseError error;
        if (!file.open(QIODevice::ReadOnly) || file.size() > 2 * 1024 * 1024) {
            invalidate(QStringLiteral("Нет данных: служба телеметрии недоступна"));
            return;
        }
        const auto doc = QJsonDocument::fromJson(file.readAll(), &error);
        const auto root = doc.object();
        timespec now{};
        clock_gettime(CLOCK_BOOTTIME, &now);
        const double age = now.tv_sec + now.tv_nsec / 1e9 - root["collected_boottime_s"].toDouble(-1);
        if (error.error != QJsonParseError::NoError || root["schema"].toInt() != 1
            || m_boot.isEmpty() || root["boot_id"].toString() != m_boot
            || !std::isfinite(age) || age < 0 || age > 5
            || !root["sensors"].isArray()) {
            invalidate(QStringLiteral("Нет данных: снимок устарел или повреждён"));
            return;
        }
        QSet<QString> seen;
        const auto rows = root["sensors"].toArray();
        for (const auto &entry : rows) {
            const auto row = entry.toObject();
            const QString objectId = row["object"].toString();
            const QString id = row["id"].toString();
            if (objectId.isEmpty() || id.isEmpty() || objectId.contains('/') || id.contains('/'))
                continue;
            const QString key = objectId + '/' + id;
            if (seen.contains(key))
                continue;
            seen.insert(key);
            if (!m_objects.contains(objectId))
                m_objects[objectId] = new KSysGuard::SensorObject(
                    objectId, row["object_name"].toString(), m_container);
            const bool text = row["type"].toString() == "text";
            if (!m_properties.contains(key)) {
                auto prop = new KSysGuard::SensorProperty(id, row["name"].toString(), m_objects[objectId]);
                prop->setDescription(row["description"].toString());
                prop->setVariantType(text ? QVariant::String : QVariant::Double);
                const QString unit = row["unit"].toString();
                prop->setUnit(text ? KSysGuard::UnitInvalid
                              : unit == "percent" ? KSysGuard::UnitPercent
                              : unit == "MHz" ? KSysGuard::UnitMegaHertz
                              : unit == "W" ? KSysGuard::UnitWatt
                              : unit == "bytes" ? KSysGuard::UnitByte
                              : unit == "seconds" ? KSysGuard::UnitSecond : KSysGuard::UnitNone);
                if (!text) {
                    prop->setMin(0);
                    if (unit == "percent")
                        prop->setMax(100);
                }
                m_properties.insert(key, prop);
                if (text)
                    m_text.insert(key);
            }
            const auto value = row["value"];
            m_properties[key]->setValue(text
                ? QVariant(value.isString() ? value.toString() : QStringLiteral("Нет данных"))
                : QVariant(value.isDouble() ? value.toDouble() : std::numeric_limits<double>::quiet_NaN()));
        }
        for (auto it = m_properties.begin(); it != m_properties.end(); ++it)
            if (!seen.contains(it.key()))
                it.value()->setValue(missing(it.key()));
        m_health->setValue(root["status"].toString());
    }

private:
    QVariant missing(const QString &key) const
    {
        return m_text.contains(key) ? QVariant(QStringLiteral("Нет данных"))
                                   : QVariant(std::numeric_limits<double>::quiet_NaN());
    }
    void invalidate(const QString &reason)
    {
        for (auto it = m_properties.begin(); it != m_properties.end(); ++it)
            it.value()->setValue(missing(it.key()));
        m_health->setValue(reason);
    }
    QString m_boot;
    KSysGuard::SensorContainer *m_container = nullptr;
    KSysGuard::SensorProperty *m_health = nullptr;
    QHash<QString, KSysGuard::SensorObject *> m_objects;
    QHash<QString, KSysGuard::SensorProperty *> m_properties;
    QSet<QString> m_text;
};

K_PLUGIN_CLASS_WITH_JSON(IntelSriovPlugin, "metadata.json")
#include "IntelSriovPlugin.moc"
