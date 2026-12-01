# Проверки прототипа и план live validation

## Что выполняется без загрузки нового драйвера

```sh
python3 -m unittest discover -s tools/tests -p 'test_*.py' -v
gcc -O2 -Wall -Wextra -Werror tools/tests/telemetry-policy-test.c -o /path/to/test-policy
/path/to/test-policy
```

Python suite: 12 tests — parsing/invalid values, policy-disabled errors, all-VF
records, null vs real zero, u64 validity, age/reset/repeated/negative samples,
rejecting >100% rather than clamping, and local fdinfo dedup/memory/capacities.

C test invokes the **same inline disclosure/response-metadata helpers as the
kernel**, enumerates 8910 policy cases and checks response layout, lengths,
version/echo/reserved-bit rejection. It is not an emulation of all kernel locks,
workqueue lifetime or the real GuC transport.

## Compile-only checks

На стенде есть headers двух разных ядер:
- Proxmox PF: `7.0.14-28-pve`;
- guest: `7.0.0-44-generic`.

Пример сборки **в отдельном source/build каталоге**:
```sh
make -C /lib/modules/$(uname -r)/build M="$PWD" -j2 \
  compat/intel_sriov_compat.ko drivers/gpu/drm/i915/i915.ko
```

Это build targets, не `install`, не `dkms install`, не `modprobe`.
Не запускать generic Makefile `load/unload/install` на рабочем PF.
Выбор указанных целей не собирает/не проверяет xe.
Отсутствие vmlinux/BTF — ограничение debug information, не разрешение игнорировать
обычные compile/link/MODPOST ошибки.

Фактический итог сборок для опубликованного commit записывается в
`VALIDATION.md`; пока его нет, не предполагать успешность только по этому примеру.

## Обязательная программа до рабочего внедрения

1. Сохранить текущие host/guest DKMS packages, initramfs, параметры и rollback.
   Назначить отдельную experimental package version.
2. Обеспечить out-of-band console; согласовать остановку всех затрагиваемых ВМ.
   PF driver нельзя безопасно выгружать из-под работающих VF.
3. Проверить на тестовом PF/VF одинаковую ветку и policy 0:
   rendering/media работают, telemetry denied, sampler не запущен.
4. Для каждой policy 1/2/3 проверить фактическое разрешение/запрет запросов
   к своим/чужим VF и global/engine groups, включая специально сформированные
   запросы (не только добросовестный viewer).
5. Проверить old PF/new VF, new PF/old VF и unsupported protocol version.
   Отказ телеметрии не должен нарушать boot, submit, display или media.
6. Нагрузить по очереди PF и каждую VF отдельно: render, compute, copy,
   VCS0/VCS1, VECS; сопоставить PF engine time с локальными guest fdinfo.
   Только после этого решать, охватывает ли PF accounting всю физическую работу.
7. Не распределять engine time по VF по одному лишь quantum/квотам.
   Для точной attribution нужен верифицированный источник VF accounting
   из firmware/driver, которого v1 не реализует.
8. Проверить 1000ms cadence, влияние sampler на idle power/RC6/frequency,
   overhead GuC и latency при нескольких одновременно опрашивающих VF.
9. Гонять request flood и неверные sizes/targets/reserved bits; оценить rate
   limit, lock contention и отсутствие регрессии submission.
10. Под provisioning load получить invalid fields без deadlock; проверить
    включение/отключение VF, FLR, pause/resume, suspend/resume, GPU reset/wedge,
    probe failure и удаление драйвера.
11. KASAN/KCSAN/lockdep при соответствующих test kernels:
    delayed worker cancellation, cache publication и lifetime/unplug.
12. Проверить stale/clock-reset/counter-reset и JSON consumers.
13. Повторить X11/Vulkan/VA-API/VNC/noVNC/xrdp приёмку базового стека.

**Пока это не выполнено, статус — prototype, not production-ready.**
Для теста реального PF→VF канала потребуется отдельное разрешение на обновление
и перезагрузку; исходники/успешная сборка не равны работающей установленной функции.
