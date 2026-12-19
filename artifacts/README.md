# Результаты проверок

[Сравнение моделей](sravnenie.json) содержит новые расчёты на валидации, тесте и наборе из 20 примеров. Для каждого варианта сохранены параметры, матрица ошибок, ответы и решение по порогу выпуска. Версии библиотек и контрольные суммы записаны в начале файла. Расчёт выполняется отдельно от MLflow и Airflow.

<a id="ci-3"></a>
## Проверка № 3 от 19 декабря 2026 года

[GitHub Actions](https://github.com/BogdanPopovich/project_request_routing_ML/actions/runs/50538315192) · [Журнал выполнения](https://github.com/BogdanPopovich/project_request_routing_ML/actions/runs/50538315192/job/155940154709) · [Архив отчётов](https://github.com/BogdanPopovich/project_request_routing_ML/actions/runs/50538315192/artifacts/17330118013)

Проверен [коммит c9e81af8a0b9ba888d7a33d9bef31835e5132ab4](https://github.com/BogdanPopovich/project_request_routing_ML/commit/c9e81af8a0b9ba888d7a33d9bef31835e5132ab4). Проверка прошла успешно, выполнено 13 тестов. Окружение проверки - Python 3.11, scikit-learn 1.6.1, MLflow 2.22.0 и Airflow 2.10.5. Тег образа -  ticket-router:c9e81af8a0b9.

В эксперименте ticket-routing две модели прошли проверку и попали в Registry ticket-router.

| Модель | Верных ответов | Отклонено невалидных | Версия Registry | MLflow run ID |
|---|---:|---:|---:|---|
| `previous` | 15/17 | 3/3 | 1 | `3cd8fce5442948d9a40750b4fee92491` |
| `candidate` | 16/17 | 3/3 | 2 | `815094f0873a46a2b434f3a6a4030e0a` |

- В DAG ticket_routing у baseline и degraded шаг validate завершился со статусом failed, а publish получил upstream_failed. После блокировки degraded активным остался candidate.
- Повтор candidate сохранил отчёт, run ID и указатель активной версии.
- Для образа проверены запуск кандидата, откат на previous и возврат на candidate. На каждом этапе [скрипт](../scripts/proverka.sh) выполняет smoke-тест сервиса.

В новых запусках сверяйте файл rezultaty.md с publish-candidate.json, publish-previous.json, airflow.json и image-tag.txt в архиве svidetelstva-proverki. Номера версий относятся к реестру конкретного запуска.

## Пример полного запуска от 6 декабря 2026 года

В папке `primer` сохранена часть результатов предыдущей проверки в GitHub Actions с Python 3.11 и scikit-learn 1.6.1. Они показывают работу инфраструктуры до обновления проекта. В этом окружении у кандидата macro-F1 на тесте составил 0,8360. Метрики нового расчёта приведены в [паспорте](../project_passport.md).

- [Прогоны MLflow и версии в Registry](primer/mlflow.json)
- [Зависимости и статусы задач Airflow](primer/airflow.json)
- [Проверка повторного запуска](primer/repeat.txt)
- [Идентификатор образа Docker](primer/image-id.txt)
- [Сводка по трём проверкам контейнера](primer/rollback.json) с версиями и ответами при запуске, откате и возврате
- [Запросы к сервису](primer/requests.jsonl) и [сводка времени ответа](primer/monitoring.json)

Команда `bash scripts/proverka.sh` создаёт новый отчёт в `artifacts/progon/rezultaty.md`. Папка `primer` при этом не используется. В GitHub Actions свежие результаты доступны в архиве `svidetelstva-proverki`.
