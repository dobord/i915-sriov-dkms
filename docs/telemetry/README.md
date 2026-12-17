# Экспериментальная PF → VF телеметрия i915 SR-IOV, v1

Ветка: `feature/pf-vf-telemetry-v1`.
База: `vm107/validated-guest-20261130` / upstream `2026.11.26`.

**Статус: исследовательский прототип, начато согласованное live-развёртывание.
Результаты и установленные ревизии — в [DEPLOYMENT.md](DEPLOYMENT.md).
Сборка и модульные тесты не заменяют проверку реального обмена GuC.**

## Назначение

Передавать в Linux-гость доступную на PF информацию через существующий GuC
Relay, без сети, QEMU Guest Agent или постоянно работающего гостевого daemon.
Реализация не изменяет rendering/display path и не эмулирует PMU/i915_perf.
Обычный `intel_gpu_top` сам по себе не начнёт показывать эти данные.

```text
PF i915: sampler workqueue, период 1000 ms
    ├─ GT frequency/RC6/throttling/reset observations
    ├─ Shared RAPL PP1 graphics power on supported Meteor Lake PFs
    ├─ PF-observed engine accounting
    └─ VF configuration/state/adverse events
                ↓ bounded in-memory cache
VF read of debugfs → GuC relay request → PF policy/rate-limit/cache-only reply
                ↓ fixed-size, versioned response
VF debugfs gtN/iov/telemetry → tools/i915-sriov-telemetry.py → JSON lines
```

По запросу владельца стенда предусмотрен режим **все VF + общий GPU**. Он
**не включён по умолчанию**: требуется осознанное действие администратора PF.
Это намеренное раскрытие сведений о других ВМ, не настройка для недоверенных tenants.

## Что передаётся

### PF / GT

- Идентификатор GT, его тип, версия graphics IP, mask движков.
- Настроенные частоты min/max/boost, аппаратные RP0/RP1/RPn.
- Actual/requested frequency, когда GT уже считается активным драйвером.
- RC6 cumulative ns, когда корректное чтение доступно в текущем режиме питания.
- Нормализованные признаки throttle: общий, PL1/PL2/PL4, thermal, PROCHOT,
  RATL, VR thermal alert/TDC.
- Счётчик reset устройства, возраст и host CLOCK_BOOTTIME время выборки.
- Наблюдаемые PF cumulative busy ns по движкам с UABI class/instance.

**Критически важно:** охват VF-нагрузки PF engine accounting ещё не подтверждён.
Он явно называется `pf_observed_busy_ns/pct`. Это **не гарантированная суммарная
физическая загрузка** и **не вклад конкретной VF**.

### Каждая включённая VF

- VFID, размер GGTT-квоты, квоты GuC contexts/doorbells.
- Scheduling execution quantum и preemption timeout.
- Scheduling/reset policies, sample period adverse events, auto provisioning.
- Paused и FLR/pause state flags.
- Количество adverse notifications и настроенные raw thresholds для cat error,
  engine reset, page fault, H2G/IRQ/doorbell storm.

Это **квоты**, не фактически занятная память/число активных contexts.
На media GT GGTT-квота берётся с root GT, как в штатном provisioning getter.
Storm event counter — количество уведомлений, не измеренное GPU-время.

### Локальная диагностика внутри гостя (опционально)

`--local-clients` отдельно читает `/proc/*/fdinfo` текущей ОС:
- DRM client IDs и PID, engine cumulative ns и объявленные capacities;
- total/shared/active/resident/purgeable memory по доступным memory regions.

Несколько fd/PID одного DRM client дедуплицируются. Разные клиенты могут
считать одни shared buffers — их память нельзя слепо суммировать.
Это данные **только текущей ОС**, не содержимое процессов других ВМ.

## Что намеренно не выдумывается

В v1 остаются `null`/неподдерживаемыми:
- точная per-VF загрузка движков на PF;
- достоверный единый physical-total GPU utilization;
- temperature, per-VF power/energy, memory bandwidth;
- фактически занятая память других VF.

На исследованном MTL PF не обнаружен привязанный к PCI GPU hwmon-каталог.
CPU package temperature/power нельзя автоматически назвать GPU-only метриками.
Распределять суммарную busy time пропорционально квотам или scheduling quantum
тоже нельзя: получатся правдоподобные, но ложные цифры.

## Политика доступа PF

Новый параметр `i915.sriov_telemetry`:

| Значение | Экспорт |
|---|---|
| `0` | Выключен; default. Нет sampler/cache allocations |
| `1` | Своя VF: configuration/state/adverse events |
| `2` | Своя VF + PF/GT/engine observations |
| `3` | Все включённые VF + PF/GT/engine observations |

Явная host-настройка для согласованного теста с доверенными гостями:

```conf
options i915 sriov_telemetry=3
```

Параметр читается на PF при инициализации. В VF он не выдаёт разрешений:
политику задаёт PF. Нет runtime write через module-param/debugfs.
Изменение режима требует согласованного driver reload/reboot.
Не выгружать PF с работающими VF. Не выполнять эту строку как shell-команду.

v1 ограничивает экспорт первыми 64 VF. Запросы не содержат произвольных
MMIO offsets, адресов памяти, имён ВМ или процессов гипервизора.
Опрашивать чужие VF можно только при policy 3.
Все режимы содержат host CLOCK_BOOTTIME sample timestamps — это тоже host metadata.

Доступ к агрегирующему debugfs file дополнительно требует `CAP_SYS_ADMIN`.
Это не полный security audit GuC transport и не гарантия отсутствия side channels.

## Интерфейс и использование после отдельного тестового развёртывания

```sh
sudo python3 tools/i915-sriov-telemetry.py \
  --pci 0000:01:00.0 --count 2 --interval 1 --local-clients
```

PCI — адрес **в данной ОС**, а не обязательно host BDF.
На PF стенда это `0000:00:02.0`, в госте `0000:01:00.0`.
Вывод — JSONL, по объекту на опрос, GT разделены. Для непрерывного режима `--count 0`.

Для KDE System Monitor ВМ107 добавлен отдельный непривилегированный plugin,
карточка Intel в «Обзоре» и страница «Intel GPU — PF/VF» с графиками и полными
доступными полями протокола. См. [исходники, сборку и восстановление UI](../../tools/systemmonitor/README.md).
GUI не получает root/CAP_SYS_ADMIN; фиксированный collector публикует только
read-only GPU snapshot для пользователя `user`.

Исходные записи:
```text
/sys/kernel/debug/dri/<PCI>/gt0/iov/telemetry
/sys/kernel/debug/dri/<PCI>/gt1/iov/telemetry
```

Debugfs должен быть доступен/смонтирован. Нет файла — это не 0% GPU:
возможны старый driver, неверный PCI или отсутствие debugfs.
На исходном немодифицированном guest driver утилита ожидаемо возвращала
код 2 и сообщает отсутствие native telemetry; локальные fdinfo могут быть доступны.

На новом VF со старым PF неизвестный запрос будет отвергнут. Новая телеметрия
не запрашивается при boot/probe, поэтому её отсутствие не должно ломать rendering.
Это проектное свойство; mixed-version runtime ещё требует live-теста.

## Качество данных и нагрузка

- Один общий PF sampler на GT, период 1000 ms, независимо от числа readers.
- GuC callback читает кэш; не вызывает MMIO, provisioning setters или новые GuC RPC.
- До 256 принятых cache requests/sec на VF на GT. Ограничение — не защита
  всего GuC transport от произвольного DoS.
- Provisioning mutex берётся через trylock; при занятости поля invalid,
  а relay callback вообще не ждёт provisioning.
- Паркованный GT не пробуждается sampler'ом через PM get; часть HW полей тогда
  invalid. На активном GT отдельные чтения могут использовать краткий forcewake.
- Age > 3000 ms помечается stale. После stop/reset cleanup кэш обнуляется.
- Возраст использует CLOCK_BOOTTIME, включая время suspend.
- Вычисление процента использует разность **host** timestamps одной записи,
  не смешивает host/guest clock epochs.
- На первой/повторной/stale выборке, reset, откате счётчика или результате >100%
  производный процент `null`, а не «обрезанный до красивых 100».
- Снимок best-effort. Несколько запросов могут пересечь обновление кэша;
  у каждой записи есть timestamp/validity. Между разными GT атомарности нет.

## Сборка, проверки и безопасное внедрение

См. [TESTING.md](TESTING.md), [PROTOCOL.md](PROTOCOL.md).
Никакой installer, service unit или автоматический reboot этой веткой не добавлен.
Текущая trial DKMS version — `2026.11.26.telemetry2`,
module version — `2026.11.26-sriov-telemetry2`.
Предыдущая trial — `telemetry1`; формат wire protocol по-прежнему v1.
DKMS собирает только i915/compat с `-j2`, не xe/kvmgt, `AUTOINSTALL=no`:
новые ядра требуют отдельного решения и проверки.
Сохранять базовый рабочий пакет/initramfs и source commit каждого deployment.
Установленные ревизии не обязаны совпадать с HEAD — см. журнал внедрения.
