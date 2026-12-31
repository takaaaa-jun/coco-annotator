# COCO Annotator

画像のバウンディングボックス・領域・キーポイントを編集するWebアプリケーションです。
[jsbroks/coco-annotator](https://github.com/jsbroks/coco-annotator)をベースにしています。
ライセンスと原著作者の表記は[LICENSE.md](LICENSE.md)を参照してください。

## 運用方針

- 本番環境はUbuntu。Windowsはローカル開発・確認用です。
- gateway経由で`/coco-annotator/`を公開します。
- ソースコードと配備設定をGitで管理し、画像・DB・秘密情報は別途用意します。
- 起動入口は`compose.yaml`です。サーバーとローカルで共通の構成を使います。

## ローカルで開発する

この PC では Docker Desktop の `desktop-linux` を使います。既存の `.env` と外部ボリュームを保持してください。`docker compose config --volumes` で構成を確認し、リポジトリ直下で実行します。

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

[COCO Annotator](http://localhost/coco-annotator/) を開き、ログインして画像と注釈を確認します。ローカルの接続には `annotator-local-edge` を使います。`.env` をサーバー向けの設定例で上書きすると、保存先が変わります。

## Ubuntuでの配備

Docker EngineとDocker Compose 2.20.0以降、gatewayを用意してください。
リポジトリは`.git`を含む形でcloneします。現在のビルドはバージョン情報のため`.git`を参照します。

1. `.env.example`を`.env`へコピーし、`SECRET_KEY`に十分に長いランダム文字列を設定します。
2. `datasets/<データセット名>/`へ画像を配置します。必要なら`models/`にもモデルを配置します。
3. Gateway リポジトリの `conf.d/coco-annotator.conf` を使います。
4. gatewayとアプリが使う`shared-gateway-net`を用意します。既存なら作成は不要です。
5. アプリのルートで以下を実行します。

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

gateway側で`nginx -t`による検証後に設定を再読み込みし、
`http://<サーバーのIPまたはホスト名>/coco-annotator/`を開きます。

### Gateway

画面は内部80番、APIは内部8000番を使います。Gateway は `shared-gateway-net` を介して両方へ接続します。Socket.IO は画面用 Nginx が中継します。API のアップロード上限は 64 MB です。ログイン Cookie は `/coco-annotator/` に限定し、`SECRET_KEY` は再起動後も維持します。

Gateway の設定を変更した場合のみ Gateway ディレクトリで次を実行します。

```sh
docker compose exec gateway nginx -t && docker compose exec gateway nginx -s reload
```

## データセットの登録

1. 画像フォルダと同じ名前のデータセットを画面で作成します。
2. `Scan`で画像を登録します。
3. 既存ボックスがある場合は`Import COCO`でJSONを取り込みます。
4. `Tasks`で完了・警告・エラーを確認します。
5. 画像を開き、編集・保存・開き直しを確認します。

COCO内の`images[].file_name`は、画像のファイル名と一致させてください。
現在の取り込み処理では、`bbox`だけで`segmentation`も`keypoints`もないデータはスキップされます。
JSONを画像フォルダに置くだけではアノテーションは取り込まれません。

画像一覧の`Contains`は通常ファイル名の部分一致で検索します。
`00001-01000`のように入力してEnterを押すと、`00001.jpg`〜`01000.jpg`のファイル番号範囲で検索します。
範囲の両端を含み、並べ替え・カテゴリ・アノテーション有無の条件とも併用できます。
対象は`00001.jpg`のように数字5桁と拡張子を持つファイル名です（番号1〜99999）。
カード左側の表示連番やDB画像IDは検索条件に使いません。拡張子がPNGなどの画像も対象です。

## 保存先とバックアップ

| 対象 | ローカル | サーバーの既定値 |
| --- | --- | --- |
| 画像・サムネイル・COCO JSON | `annotator-replica_images` | `./datasets` |
| MongoDB（注釈・カテゴリ・ユーザー） | `annotator-local-mongo-v1` | `coco-annotator_mongodb_data` |
| モデル | `./models`（読み取り専用） | `./models` |
| 認証情報 | `.env` | `.env` |

通常の停止には `docker compose stop` を使います。ボリュームの削除は避けてください。画像と DB は別々にバックアップします。DB 移行時は書き込みを止め、`mongodump` と `mongorestore` で同じ MongoDB バージョンに復元し、コレクションの件数を照合します。稼働中の DB ファイルの直接コピーは避けます。

この PC の旧画像と移行前の DB は `backups/legacy-local/` に保管しています。現行データの復元には最新のバックアップを使ってください。

## ログ

```sh
docker compose logs -f --tail 100 backend workers
docker compose logs --tail 100 database
```

## ディレクトリ

| 場所 | 役割 |
| --- | --- |
| `client/` | Vue製の画面と配信用Nginx設定 |
| `backend/webserver/` | Flask APIとAPI・ワーカー共通Dockerfile |
| `backend/database/` | MongoDBモデル |
| `backend/workers/` | 取り込み・出力・スキャンなどの非同期処理 |
| `backend/tests/` | バックエンドの既存テスト |
| `backend/Dockerfile` | Python依存環境の再構築用定義。通常起動では既成イメージを使用 |
| `docs/` | 操作と運用の手順 |
| `models/` | オプションのモデル取得スクリプト |

## テストと関連資料

- 画面は `client/` で `npm ci` 後に `npm test -- --runInBand` を実行します。
- カテゴリ公開は pytest と mongomock を用意し、ルートで `python -m pytest backend/tests/test_publish.py -q` を実行します。実 DB を使うテストは隔離した検証環境で実施します。
- [カテゴリ確認](docs/category-review.md)・[カテゴリ同期](docs/category-taxonomy-sync.md)・[編集保存](docs/editor-save-format.md)・[ログイン](docs/login-troubleshooting.md)
- [バックエンド](backend/README.md)・[クライアント](client/README.md)・[貢献ガイド](docs/CONTRIBUTING.md)
