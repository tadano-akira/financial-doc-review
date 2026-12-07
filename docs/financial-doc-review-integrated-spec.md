# 金融商品説明資料レビューシステム 統合仕様書（レビュー記憶機能を含む）

-   文書名：金融商品説明資料レビューシステム 統合仕様書
-   システム名：Financial Document Review
-   文書バージョン：0.4（統合版）
-   作成日：2026-12-08
-   ステータス：PoC向け設計案
-   統合元：
    -   `financial-doc-review-spec-v0.3.md`（v0.3、2026-11-15）
    -   `personal-memory-system-design.md`（2026-11-09）

### 改訂の要点（v0.3 → 統合版 0.4）

| 変更点 | 内容 |
|---|---|
| 用語 | 「ガイドライン」を「レビュールール集」に改める（識別子の対応は付録Aを参照） |
| 長期記憶 | Personal Memory System の設計を「レビュー記憶」として取り込む（第9章） |
| DB | 記憶機能を含めてSQLiteに統一する。PostgreSQL / pgvector は採用しない |
| 実行環境 | Dockerを利用しない。Python仮想環境（venv）で稼働させる |
| LLM連携 | LangChainを採用する。v0.3の最小依存方針の例外として、利用範囲を限定する |
| 非同期処理 | BackgroundTasksから、Celery + Redisに移行する。ジョブの状態はSQLiteで管理する |
| 観測 | Langfuseを必須とする。API利用料を検査・検査項目・チェーン単位でトレースする（第16章） |
| 構成整理 | v0.3の第20章（複数適用）と第21章（最小依存・技術検証方針）を本文へ統合する |

------------------------------------------------------------------------

## 1. はじめに

### 1.1 目的

本システムは、金融商品の説明資料（Wordファイル）を、資料種別に応じて選択・適用される複数のレビュールール集（Markdownファイル）と照合するWebアプリケーションである。説明資料に不足している観点、説明不足、禁止事項への抵触、内容の誤り・矛盾などを検出する。

検査結果として、指摘箇所、レビュールール集上の根拠、問題の理由、修正案をWeb画面に提示する。

さらに、担当者の確認結果や案件ごとの確定事項を「レビュー記憶」として蓄積し、後続の検査で参照する。これにより、使うほどレビューの精度と一貫性が向上するかを検証する。

本システムはレビュー作業を支援するものである。法令・規制への適合性や金融商品の適切性は保証しない。最終判断および修正内容の採否は担当者が行う。

### 1.2 PoCの目的と本番運用との切り分け

PoCの目的は「金融商品・法令の適法性を判断すること」ではない。「PythonとOpenAI APIを中心とした、依存関係の少ない文書レビューシステムの技術的実現性を検証すること」である。

今回のPoCで使用するレビュールール集とWord文書は、技術検証用のサンプルである。本番運用における正式な審査基準・商品資料ではない。

-   PoC用レビュールール集の内容・表現を、本番運用の基準として扱わない。
-   本番運用では、専門家・所管部門が作成し、必要な承認を経たレビュールール集を使用する。
-   本番用レビュールール集の妥当性、法令上の根拠、適用範囲、改訂管理は、システム外の作成・承認プロセスで担保する。
-   システムは、登録されたレビュールール集と文書を照合し、レビュー候補・根拠・修正案を提示する支援ツールとする。
-   AIの出力は、法令適合性、商品内容の正確性、販売資料としての承認を保証しない。

PoCの主な評価対象は次のとおりとする。

-   文書抽出精度
-   レビュールール集の項目化
-   検索方式の比較
-   AI評価品質
-   根拠箇所の追跡性
-   再現性
-   API利用量・応答時間
-   実装・運用負荷
-   レビュー記憶による精度変化

### 1.3 対象範囲

| 項目 | 初期想定 |
|---|---|
| 対象文書 | 金融商品の説明資料 |
| 説明資料形式 | Word（`.docx`） |
| 説明資料規模 | 最大約10,000文字を目安 |
| レビュールール集形式 | Markdown（`.md`） |
| レビュールール集数 | 複数登録可能 |
| 資料種別 | 複数登録可能。資料種別ごとに適用レビュールール集を設定 |
| レビュールール集規模 | 1レビュールール集あたり約10～50ページを想定 |
| レビュールール集内容 | 必須記載事項・推奨事項・禁止事項等が明記済み |
| レビュー記憶 | 担当者の確認結果・案件の確定事項・判断ルールを記憶し、検査時に参照 |
| 利用形態 | Webブラウザからアップロード・検査 |
| 原本の扱い | アップロードしたWord原本は変更しない |
| 修正案 | Web画面に別途表示 |
| 初期実行環境 | Local PC（Windows）上のPython仮想環境 |
| 将来実行環境 | T430-server（Ubuntu）上のPython仮想環境 + systemd |

### 1.4 対象外（初期版）

-   Word原本への修正内容の自動反映
-   PDFの直接アップロード・解析
-   複数ユーザーによる同時編集・承認ワークフロー
-   法令データベースとの自動照合
-   AIによる法令適合性の自動確定
-   金融商品の市場データや外部情報を用いた事実確認
-   Docker / コンテナによる実行
-   PostgreSQL等の外部DBサーバー
-   専用ベクトルデータベース
-   LangGraph・LangChain Agentによる自律的なツール実行
-   画像OCR・Vision解析（別途検証）
-   Wordの実ページ番号の確定（別途検証）
-   レビュー記憶によるレビュールール集原本の自動書き換え
-   汎用チャットUI

### 1.5 用語

| 用語 | 定義 |
|---|---|
| レビュールール集 | 説明資料の検査基準を記述したMarkdown原本。資料種別ごとに複数適用できる |
| 検査項目 | レビュールール集から抽出した個々の要求事項・禁止事項 |
| 資料種別 | 目論見書、商品説明書など、適用するレビュールール集を決める分類 |
| 案件 | 同一商品・同一資料系列のレビュー単位。レビュー記憶の主要なスコープ |
| 人間確認 | 担当者がAIの指摘を確認し、結果とメモを登録すること |
| レビュー記憶 | 人間確認・案件情報・判断ルールを構造化して保存したもの |

------------------------------------------------------------------------

## 2. システムの基本方針

### 2.1 最小依存構成の原則

PythonアプリケーションとOpenAI APIを中心に構成する。外部ミドルウェアやフレームワークへの依存を抑える。

| 区分 | 方針 | 備考 |
|---|---|---|
| Web/API | FastAPI | 単一アプリケーション |
| HTML | Jinja2 | サーバーサイドレンダリング |
| 画面更新 | HTMX | 必要な画面だけで利用 |
| Word解析 | python-docx | DOCX本文・表・構造の抽出 |
| Markdown解析 | Python標準ライブラリ中心 | 実ファイルの記法に応じて最小限の追加 |
| DB | SQLite（標準ライブラリ `sqlite3`） | 別DBサーバーを設けない。記憶もSQLiteで管理 |
| LLM連携 | LangChain（`langchain-core` / `langchain-openai`） | 2.3の範囲に限定して利用 |
| ベクトル計算 | NumPy | Embedding検索を使う場合のみ |
| キーワード検索 | SQLite FTS5（trigram） | 利用不可の環境ではPython側検索にフォールバック |
| トークン計測 | tiktoken | チャンク分割の上限判定 |
| ジョブ基盤 | Celery | Worker と Beat を別プロセスで稼働 |
| メッセージブローカー | Redis | Celeryのキューとしてのみ使用。Dockerを使わずOS上に導入 |
| LLMトレース・コスト計測 | Langfuse（必須） | Python SDK + LangChain連携。接続先はopenai-query-appの既存セルフホストLangfuse |
| 実行環境 | Python 3.12 venv | Dockerは利用しない |
| ログ | Python logging | 本文・機密情報を記録しない |

LangChain、Langfuse、Celery + Redisは、v0.3の最小依存の原則に対する意図的な例外である。いずれも役割を限定して採用する（2.3、13章、16章）。

以下は採用しない。

-   Docker / Docker Compose
-   PostgreSQL等の外部DBサーバー
-   専用ベクトルデータベース
-   LangGraph、LangChain Agent
-   複数コンテナに分割したマイクロサービス構成

以下は必要性が確認された場合に限り、後続フェーズで採否を判断する。

-   Microsoft Presidio（PII検知）
-   sqlite-vec拡張（ベクトル検索の高速化）
-   Reranking

### 2.2 技術選定理由

-   **FastAPI**：軽量で、Pythonによる文書処理・LLM連携と親和性が高い。
-   **Jinja2 + HTMX**：SPAを構築せず、シンプルなWeb UIを実装できる。
-   **python-docx**：DOCXの段落、見出しスタイル、表などを抽出できる。
-   **LangChain**：OpenAIモデルの呼び出し、プロンプト、構造化出力、再試行、並列実行を共通部品で扱える。検査チェーンと記憶抽出チェーンが増えるため、呼び出し方式を統一する効果が大きい。
-   **SQLite**：PoCの文書数・利用者数であれば、DBサーバーなしで運用できる。ファイル1つでバックアップ・移行できる。
-   **SQLite FTS5**：追加ソフトウェアなしで全文検索を実装できる。trigramトークナイザーで日本語の部分一致に対応する。
-   **venv**：Dockerを使わず、Local PCとUbuntuで同じ `requirements.txt` から環境を再現できる。
-   **Celery + Redis**：Webプロセスの停止でジョブを失わない。再試行、キューの分離、定期実行（Beat）、Worker異常時の再配送を、自前で実装せずに使える。検査と記憶処理を別キューで並行させられる。
-   **Langfuse**：LLM・Embeddingの呼び出しごとに、トークン数と費用をトレースとして記録できる。検査・検査項目・チェーン・検索方式・記憶の有無といった単位で、API利用料を細かく集計できる。LangChainとはコールバックで連携できる。

### 2.3 LangChainの採用範囲

v0.3ではLangChainを不採用としていた。統合版では、最小依存の原則の例外として採用する。理由は次のとおり。

-   評価・禁止事項・横断チェックに加え、記憶抽出・記憶統合のチェーンが増える。
-   構造化出力、再試行、並列実行、トークン計測を各チェーンで個別実装すると重複が多い。
-   モデル差し替えや、Langfuseへのトレース送信をコールバックで共通化できる。

依存を増やしすぎないよう、利用範囲を次に限定する。

| 用途 | 利用する部品 | 備考 |
|---|---|---|
| チャットモデル | `langchain_openai.ChatOpenAI` | `use_responses_api=True` でResponses APIを使用 |
| Embedding | `langchain_openai.OpenAIEmbeddings` | バッチ送信。ベクトルはSQLiteへ自前保存 |
| プロンプト | `langchain_core.prompts.ChatPromptTemplate` | `app/prompts/*.md` を読み込んで生成 |
| 構造化出力 | `with_structured_output(PydanticModel)` | 出力後にアプリ側で再検証する |
| チェーン | LCEL（`prompt \| model`） | 評価・禁止事項・横断・記憶抽出・記憶統合ごとに定義 |
| 再試行 | `Runnable.with_retry()` | 一時的なAPIエラー・レート制限に対応 |
| 並列実行 | `Runnable.batch(..., config={"max_concurrency": n})` | レート制御を兼ねる |
| 検索器 | `langchain_core.retrievers.BaseRetriever` を継承した自前実装 | SQLite FTS5 / NumPy を内部で利用 |
| トークン計測 | `AIMessage.usage_metadata` | `token_usage` の記録に使用 |
| トレース | Langfuse SDKのLangChain用 `CallbackHandler` | 全チェーンの実行時に `config={"callbacks": [...]}` で渡す |

利用しないもの：

-   `langchain`（本体パッケージ）、`langchain-community`
-   LangChainのベクトルストア連携（Chroma、FAISS等）
-   LangChainの会話メモリクラス（記憶はSQLiteの自前スキーマで管理する）
-   LangGraph、Agent、ツール呼び出し

LangChain関連パッケージはバージョンを固定する。更新時は第17章の回帰テストを実施する。

### 2.4 OpenAI APIの役割分担

| API | 用途 |
|---|---|
| Responses API | 適合性評価、禁止事項の文脈評価、横断チェック、修正案生成、記憶抽出、記憶統合 |
| Embeddings API | 検査項目・説明資料チャンク・レビュー記憶のベクトル化（比較検証で採否を決定） |

Embeddingは関連箇所を検索するために使用する。最終的な適合性判定はLLMに行わせる。類似度スコアだけで適合・不適合を決定しない。

------------------------------------------------------------------------

## 3. システム構成

### 3.1 論理構成

``` mermaid
flowchart TD
    U["Web Browser"] -->|HTTP/HTTPS| F["FastAPI Application"]

    subgraph APP["Financial Document Review (Web)"]
      F --> DP["Document Parser"]
      F --> RM["Rule Set Manager"]
      DP --> CM["Chunk Manager"]
      RM --> RE["Rule Extractor"]
      F --> JQ["Job Table (SQLite)"]
      F --> MM["Memory Management"]
    end

    F -->|enqueue| RD[("Redis<br/>(Celery broker)")]
    BT["Celery Beat"] -->|定期タスク| RD

    subgraph WK["Celery Worker (analysis / memory / maintenance)"]
      TK["Celery Tasks"] -.状態更新.-> JQ
      TK --> AR["Analysis Runner"]
      AR --> RT["Retrievers<br/>(direct / keyword / embedding / hybrid)"]
      AR --> MR["Memory Retrieval"]
      RT --> CB["Context Builder"]
      MR --> CB
      CB --> EV["Evaluation Chains"]
      EV --> CC["Consistency Chain"]
      CC --> RG["Report Service"]
      TK --> MX["Memory Extraction"]
      TK --> MC["Memory Consolidation"]
    end

    RD -->|consume| TK

    EV <-->|ChatOpenAI| OA["OpenAI API"]
    CC <-->|ChatOpenAI| OA
    MX <-->|ChatOpenAI| OA
    MC <-->|ChatOpenAI| OA
    RT <-->|OpenAIEmbeddings| OA

    WK -. "trace / usage / cost" .-> LF["Langfuse"]
    APP -. "trace (import時のEmbedding)" .-> LF

    APP --> DB[("SQLite")]
    WK --> DB
    APP --> FS[("Local File Storage")]
    DB <--> MD["Memory Markdown<br/>Export / Import"]
```

長時間処理（検査・記憶抽出・記憶統合）は、WebがRedis経由でCeleryタスクとして投入する。Celery Workerがタスクを実行する。WebとWorkerは同じSQLiteファイルを共有し、ジョブの状態はSQLiteで管理する。

### 3.2 コンポーネントの責務

| コンポーネント | 主な責務 |
|---|---|
| Document Parser | DOCXの見出し、段落、表、画像の位置を抽出する |
| Chunk Manager | 章・節・段落の構造を維持して分割する |
| Rule Set Manager | Markdown原本、版、資料種別との適用関係を管理する |
| Rule Extractor | Markdownから検査項目を構造化する |
| Retrievers | 検索方式A〜Dごとに候補チャンクを取得する |
| Analysis Runner | 検査ジョブの全体制御、結果の保存 |
| Evaluation Chains | MUST / SHOULD / MUST NOT の評価を行うLangChainチェーン |
| Consistency Chain | 文書全体・章間の矛盾を検査する |
| Memory Retrieval | 検査に関連するレビュー記憶を検索する |
| Context Builder | 検査項目・原文・記憶をトークン予算内でプロンプトに組み立てる |
| Memory Extraction | 人間確認・案件情報からレビュー記憶を抽出する |
| Memory Consolidation | 記憶の重複・矛盾・陳腐化を整理する |
| Memory Management | 記憶の一覧・編集・承認・削除、Markdown出力・取込 |
| Report Service | 判定の補正、指摘事項・修正案の画面用データ化 |
| Celery Tasks | Redisからタスクを受け取り、`jobs` の状態を更新しながら冪等に実行する |
| Celery Beat | 記憶統合・利用量集計・ジョブ整理を定期投入する |
| Tracing | Langfuseのトレース生成、メタデータ付与、Embedding呼び出しの手動記録、送信内容のマスキング |

### 3.3 外部接続

アプリケーションからOpenAI APIへHTTPSで接続する。APIキーは環境変数から取得する。ソースコード、DB、ログ、ブラウザへは出力しない。

`ChatOpenAI` / `OpenAIEmbeddings` の生成は `app/llm/models.py` に集約する。チェーンやサービスはモデルを直接生成しない。モデル名、タイムアウト、再試行回数、同時実行数は設定値として1か所で管理する。

------------------------------------------------------------------------

## 4. レビュールール集管理仕様

### 4.1 原本管理

-   レビュールール集の原本はMarkdownファイルとする。
-   原本は人間が編集・レビューする。
-   アプリケーションは原本を解析し、検査項目を構造化してSQLiteに登録する。
-   AIにレビュールール集の意味を自由に解釈させて検査項目を新規作成する方式は、必須としない。
-   パーサーは実際のMarkdownの書式に合わせて実装する。固定フォーマットへの全面書き換えを前提としない。
-   レビュー記憶から得たルール改善案は「変更提案」として提示する。原本の変更は人間が行う（9.6参照）。

### 4.2 検査区分

| 区分 | 意味 | 主な検査方法 |
|---|---|---|
| MUST | 必須記載事項 | 関連箇所検索、存在確認、内容評価 |
| SHOULD | 推奨事項 | 関連箇所検索、説明品質評価 |
| MUST NOT | 禁止事項 | キーワード・意味検索、文脈評価 |

禁止事項は、単純な文字列一致のみで違反と判定しない。否定文、引用、注意喚起、禁止事項自体の説明など、文脈によって違反ではない場合をLLMで確認する。

### 4.3 検査範囲と確認主体

検査項目は、評価の範囲と確認主体を持つ。

| 属性 | 値 | 意味 |
|---|---|---|
| scope | item | 項目単位で評価する |
| | cross | 文書全体の横断チェックで評価する |
| | legal | 法令・規制に関わる項目。AIは補助に限定する |
| review_owner | ai | AIの一次評価で足りる |
| | ai_assisted | AIが候補を出し、人間が確認する |
| | human_required | 人間の確認を必須とする |

### 4.4 検査項目のデータモデル

| 属性 | 説明 |
|---|---|
| item_code | 検査項目コード。全レビュールール集を通して一意（例：PRO-3-05） |
| rule_set_id | 所属するレビュールール集ID |
| rule_set_version_id | 所属する版ID |
| category | 商品概要、リスク、手数料等の分類 |
| title | 検査項目名 |
| scope | item / cross / legal |
| requirement_type | MUST / SHOULD / MUST NOT |
| requirement | 要求事項・禁止事項 |
| criteria | 判定基準 |
| applicability_condition | 適用条件（例：外貨建て資産を含む場合） |
| review_owner | ai / ai_assisted / human_required |
| severity | critical / high / medium / low |
| keywords | キーワード検索用の語句 |
| reference_chapters | 参照すべき章の目安 |
| source_file / source_heading / source_reference | 出典 |
| content_hash | 項目内容のハッシュ（変更検知・Embedding再利用） |

### 4.5 Markdown記述例

``` markdown
# 金融商品説明資料レビュールール集

## 1. 商品概要

### PRO-1-01 商品の基本的な仕組み

- 区分: MUST
- 重要度: high

要求事項:
商品の基本的な仕組みを説明すること。

判定基準:
投資対象、運用方法、収益の仕組みが
読者に理解できるように記載されていること。

## 2. 禁止事項

### PRO-2-01 利益保証表現

- 区分: MUST NOT
- 重要度: critical

禁止事項:
将来の利益を保証する表現を使用しないこと。

判定基準:
利益が確実に得られると誤認させる表現が
含まれていないこと。
```

上記は記述形式の例である。実際の原本の構造に合わせてパーサーを実装する。

### 4.6 構成とディレクトリ

1つのレビュールール集は、1つまたは複数のMarkdownファイルで構成できる。

``` text
rule-sets/
├── prospectus/
│   ├── manifest.yaml
│   └── rules.md
└── common/
    ├── manifest.yaml
    └── common-rules.md
```

単一ファイルのレビュールール集も許容する。複数ファイルの場合は、レビュールール集単位でファイル群と版を管理する。

### 4.7 登録・更新フロー

1.  Markdownファイル（群）を読み込む。
2.  ファイル群のハッシュ値を計算する。
3.  ハッシュが変わっていれば、新しい版を作成する。
4.  見出し構造を解析する。
5.  検査項目の属性（4.4）を抽出する。
6.  必須属性・コード重複・解析エラーを検証する。
7.  検査項目を版に紐づけて保存する。
8.  Embedding検索を使う場合は、未計算の項目だけEmbeddingする。
9.  FTS5インデックスを更新する。
10. 登録件数・警告を画面に表示する。

検査項目は版ごとに保持する。過去の検査結果が参照する版は削除しない。Embeddingは入力テキストのハッシュで共有し、未変更の項目は再計算しない。

### 4.8 資料種別とレビュールール集の適用

| 資料種別 | 適用レビュールール集の例 |
|---|---|
| 目論見書 | 目論見書レビュールール集 + 金融商品共通レビュールール集 |
| 商品説明書 | 商品説明書レビュールール集 + 金融商品共通レビュールール集 |
| 契約締結前交付書面 | 契約締結前交付書面レビュールール集 |
| 運用報告書 | 運用報告書レビュールール集 |

上記は例である。実際の資料種別とレビュールール集は管理画面で登録・設定する。

-   資料種別とレビュールール集の関係は多対多とする。
-   1つの資料種別に複数のレビュールール集を適用できる。
-   共通レビュールール集は複数の資料種別から再利用する。複製しない。
-   初期版では、関連付けられた有効なレビュールール集をすべて検査対象とする。
-   同一の資料種別に同じレビュールール集を重複登録できない。
-   検査履歴がある資料種別は物理削除せず、無効化する。

------------------------------------------------------------------------

## 5. Word文書解析仕様

### 5.1 入力形式

初期版では `.docx` のみを受け付ける。旧形式 `.doc`、PDF、パスワード保護文書、破損ファイルは対象外とし、画面にエラーを表示する。

アップロード時にファイルサイズ、拡張子、実際のファイル形式を検証する。ファイル名はそのまま保存パスに使用しない。システム側で生成したIDを用いる。

### 5.2 抽出対象

| 項目 | 抽出内容 |
|---|---|
| 見出し | Heading 1、Heading 2等のスタイル |
| 段落 | 本文、段落順序 |
| 表 | 表番号、行・列、セル内容 |
| 画像 | 位置のみ（内容は解析しない） |
| 文書情報 | ファイル名、ハッシュ値、登録日時 |

抽出結果は、段落・表・画像の並び（ブロック）として保存する。結果画面で原文位置を示すためである。

### 5.3 根拠位置とページ番号

python-docxで取得できる構造情報を、根拠位置の基本情報とする。

-   文書ID・ファイルハッシュ
-   章・節見出し
-   段落通番（ブロック番号）
-   表番号・行・列・セル
-   根拠となる原文引用
-   抽出要素の内部ID

DOCXに固定されたページ番号情報がない場合、python-docxだけでは実際のページ番号を確定できない。ページ番号の表示は必須要件としない。必要になった場合は、Word互換レンダリング等の追加手段を別途検証する。レンダリングエンジンを初期構成の必須依存にしない。

### 5.4 画像・図表の扱い

-   画像内の文字、グラフ、図形、SmartArt等は、本文と同等の解析を保証しない。
-   画像・図表を検出した場合は、未解析要素として記録・表示する。
-   画像や図表が検査結果に影響する可能性がある場合は、人間確認対象とする。
-   Vision対応モデルへの画像送信は、コスト・品質・情報管理上の許可を確認したうえで追加検証する。
-   OCRライブラリや画像処理ミドルウェアを必須依存にしない。

### 5.5 見出しと構造の扱い

Wordの見出しスタイルを優先して章・節を識別する。見出しスタイルがない文書では、番号付き見出し等による補助解析を行う。誤認識の可能性があるため、解析結果の確認画面を用意する。

### 5.6 チャンク分割

| 項目 | 初期目安 |
|---|---|
| 基本単位 | 章・節 |
| 目標サイズ | 500～800トークン |
| 最大サイズ | 約1,200トークンを目安 |
| オーバーラップ | 80～120トークンを目安 |
| 分割優先順位 | 章 → 節 → 段落 |

固定文字数だけで分割せず、見出し・段落構造を優先する。長い節は段落境界で分割する。短い節は複数段落をまとめる。日本語は文字数とトークン数が一定比率にならないため、tiktokenで実際のトークン数を計測する。

チャンクはLangChainの `Document` に変換して検索器・チェーンへ渡す。`metadata` には章・節・段落範囲・表参照を格納する。

------------------------------------------------------------------------

## 6. 検索仕様

### 6.1 検索方式の比較検証

OpenAI APIの利用は決定事項とする。一方、Embedding検索を全検査の必須経路とするかは、PoCで有効性を測定して決定する。

対象文書は約10,000文字、チャンク数は10～30個程度を想定する。この規模では、文書全体または関連章を直接LLMに渡す方式が成立する可能性がある。そのため、次の4方式を比較する。

| 方式 | `retrieval_mode` | 内容 | 検証目的 |
|---|---|---|---|
| A：直接評価 | direct | 文書全体または章単位の原文と検査項目をLLMへ渡す | 検索工程を省略できるか |
| B：キーワード検索 | keyword | 検査項目のキーワード・数値・固有語で候補を抽出 | 決定的な検索で十分か |
| C：Embedding検索 | embedding | コサイン類似度で関連チャンクを抽出 | 言い換え・意味的関連への効果 |
| D：ハイブリッド | hybrid | BとCを併用 | Recall・Precisionの改善効果 |

比較時は正解ラベル付きデータを使い、次を記録する。

-   見逃し率・誤検知率
-   根拠箇所の正確性
-   API呼び出し回数・トークン数
-   応答時間
-   実装の複雑さ

評価結果によっては、Embeddingを使わず、LLMとキーワード検索のみで実装する選択肢も残す。

### 6.2 検索器の実装

B〜Dは、`BaseRetriever` を継承した検索器として実装する。Aは検索器を使わず、章単位の原文をそのままContext Builderへ渡す。

| 検索器 | 実装 |
|---|---|
| `FtsRetriever` | SQLite FTS5（trigram） |
| `VectorRetriever` | SQLite BLOB + NumPyによるコサイン類似度 |
| `HybridRetriever` | 上記2つをReciprocal Rank Fusion（RRF）で統合 |

### 6.3 キーワード検索

-   日本語は分かち書きされないため、FTS5は `tokenize='trigram'` を使用する。
-   trigramはSQLite 3.34以降が必要である。起動時に利用可否を確認する。
-   FTS5が使えない環境では、Python側の部分一致検索にフォールバックする。
-   2文字以下の語（例：「元本」）はtrigramで検索できないため、部分一致で補う。

### 6.4 Embedding

-   初期候補は `text-embedding-3-small` とする。
-   `OpenAIEmbeddings.embed_documents` でバッチ送信する。
-   ベクトルはfloat32のBLOBとしてSQLiteに保存し、入力テキストのハッシュとモデル名で再利用する。
-   異なるモデル・次元数のベクトルを混在させて比較しない。モデル変更時は全対象を再計算する。
-   ベクトル数が少ない間は専用インデックスを導入しない。総当たり計算で十分かを測定する。

### 6.5 類似度の扱い

-   類似度は検索順位付けに使う。適合性の判定値ではない。
-   類似度が低いことだけを理由に「欠落」と断定しない。
-   閾値は固定せず、評価データで調整する。

### 6.6 検索件数

初期値として、検査項目ごとに上位5件程度のチャンクを候補とする。関連箇所が複数章にある可能性があるため、章単位に範囲を限定しすぎない。

------------------------------------------------------------------------

## 7. 検査・評価エンジン仕様

### 7.1 全体フロー

1.  ユーザーがWordファイルをアップロードし、資料種別と案件を選択する。
2.  システムが資料種別に紐づく有効なレビュールール集を取得し、名前と版を画面に表示する。
3.  ユーザーが検索方式（A〜D）と記憶の利用有無を確認し、検査を開始する。
4.  検査ジョブを登録し、Celeryのanalysisキューに投入する。以降はCelery Workerが処理する。
5.  DOCXを解析し、ブロックとチャンクを作成する。
6.  検索方式に応じて、検査項目ごとの候補原文を取得する。
7.  記憶を利用する場合は、案件・資料種別に関連するレビュー記憶を検索する。
8.  MUST / SHOULD / MUST NOT ごとに評価チェーンを実行する。
9.  文書全体の横断チェックを行う。
10. 判定を補正し、指摘事項と修正案を統合する。
11. 検査結果と適用レビュールール集の版を保存する。
12. 結果画面に表示する。進捗はHTMXのポーリングで更新する。

資料種別に有効なレビュールール集が1つもない場合は、検査を開始しない。管理者に設定を促すエラーを表示する。

### 7.2 MUST（必須記載事項）

-   関連する文章を検索する（方式Aでは章単位の原文を渡す）。
-   記載の有無だけでなく、判定基準を満たすかLLMで評価する。
-   記載が確認できない場合も、検索漏れの可能性を考慮する。
-   根拠が不十分な場合は `uncertain` とする。

### 7.3 SHOULD（推奨事項）

-   説明の充実度、明確さ、読者にとっての理解可能性を評価する。
-   不足があれば改善案を提示する。
-   推奨事項の未記載を、必須違反と同じ扱いにしない。

### 7.4 MUST NOT（禁止事項）

-   禁止語句・禁止表現をキーワード検索する。
-   必要に応じて、意味的に類似する表現をベクトル検索する。
-   候補箇所を禁止事項チェーンに渡し、文脈を評価する。
-   否定文、引用、注意喚起、レビュールール集の説明などを区別する。
-   禁止表現が含まれるだけで違反を確定しない。
-   該当箇所と理由を必ず提示する。

### 7.5 判定ステータス

| status | 表示名 | 意味 |
|---|---|---|
| compliant | 適合 | 要求事項を満たしている |
| partial | 一部不足 | 関連説明はあるが不十分 |
| non_compliant | 不適合 | 禁止事項、誤り、矛盾等が確認された |
| missing | 欠落 | 必要な説明が文書内で確認できない |
| uncertain | 要確認 | 情報不足、抽出不備、判断困難等 |
| not_applicable | 対象外 | 適用条件を満たさない |

区分（MUST等）と判定ステータスは別属性として保持する。AIの一次判定（補正前）と補正後の判定も別に保持する。

### 7.6 文書全体の横断チェック

個別評価の後、次を確認する。

-   章をまたいだ説明の矛盾
-   商品条件・数値・手数料等の不一致
-   商品概要とリスク説明の整合性
-   重複説明の不整合
-   必須項目の評価漏れ
-   個別チャンクでは発見しにくい全体的な説明不足

トークン上限を超える場合は章単位に分け、段階的に評価する。案件のproject記憶に確定事項がある場合は、確定値との不一致も確認する。

### 7.7 LangChainチェーン構成

| チェーン | 入力 | 出力スキーマ | プロンプト |
|---|---|---|---|
| `evaluation_chain` | 検査項目、候補原文、レビュー記憶 | `FindingOutput` | `prompts/evaluation.md` |
| `prohibition_chain` | 禁止事項、候補箇所、レビュー記憶 | `FindingOutput` | `prompts/prohibition_check.md` |
| `consistency_chain` | 個別評価結果、関連章、案件の確定事項 | `ConsistencyOutput` | `prompts/consistency_check.md` |
| `memory_extraction_chain` | 人間確認の結果・メモ、指摘内容 | `MemoryExtractionOutput` | `prompts/memory_extraction.md` |
| `memory_consolidation_chain` | 類似記憶のグループ | `ConsolidationOutput` | `prompts/memory_consolidation.md` |

各チェーンは次の形で構成する。

``` python
chain = (
    ChatPromptTemplate.from_messages([
        ("system", system_prompt),
        ("human", human_template),
    ])
    | chat_model.with_structured_output(FindingOutput)
).with_retry(stop_after_attempt=3)

results = chain.batch(inputs, config={"max_concurrency": 4})
```

-   共通ルール（`prompts/common_rules.md`）はsystemプロンプトに結合する。
-   プロンプトファイル内のリテラルの `{` `}` は、`{{` `}}` でエスケープする。
-   プロンプトにはバージョンを付与し、検査結果に保存する。

### 7.8 出力の検証

構造化出力を使っても、モデル出力をそのまま確定しない。次を検出する。

-   必須項目の欠落
-   未知の判定値・区分
-   根拠のチャンクIDが候補に存在しない
-   引用文がチャンク原文に含まれない
-   参照した記憶IDが投入した記憶に存在しない

不正な引用は破棄し、`evidence_rejected` に記録する。根拠が残らない場合は `uncertain` とする。APIエラー・タイムアウト時は状態を記録し、再実行可能にする。

### 7.9 LLMへの入出力

入力には少なくとも次を含める。

-   検査項目コード・区分・要求事項・判定基準・適用条件
-   レビュールール集の出典
-   関連する原文と位置情報
-   関連するレビュー記憶（参照データとして明示。9.5参照）
-   評価指示

出力例：

``` json
{
  "item_code": "PRO-3-05",
  "requirement_type": "MUST",
  "status": "partial",
  "severity": "high",
  "target_locations": [
    {"chapter": "第2章", "section": "2.1", "chunk_id": "C003"}
  ],
  "evidence": [
    {"quote": "外貨建て資産を対象として運用します。", "chunk_id": "C003"}
  ],
  "reason": "為替変動による円換算後の損失可能性の説明が不十分です。",
  "missing_or_unclear": "為替変動リスクの具体的な説明",
  "suggestion": "為替変動によって円換算後の資産価値が変動し、損失が発生する可能性について説明を追加してください。",
  "used_memory_ids": ["M0012"],
  "confidence": 0.82,
  "needs_human_review": true
}
```

### 7.10 根拠・修正案の制約

-   `evidence` はアップロード文書の原文に限定する。
-   根拠がない場合は空配列とし、欠落または要確認として扱う。
-   修正案はレビュールール集に沿った草案とする。
-   商品の条件・数値・手数料・リスク等が不明な場合、LLMに事実を補完させない。不明な情報はプレースホルダーで示す。
-   レビュー記憶は判定の補助情報である。レビュールール集の要求を緩和・上書きする根拠にしない。
-   最終的な修正・採否は人間が判断する。

### 7.11 法令・規制項目の扱い

`scope=legal` の検査項目について、AIによる法令適合性の自動確定は行わない。

-   AIは関連記載の抽出、確認候補の提示、根拠箇所の整理に限定する。
-   `review_owner=human_required` の項目は、AIの判定にかかわらず人間確認を必須とする。
-   AIの一次評価状態と人間確認状態を分離して保持する。
-   人間確認が完了していない項目を、承認済み・法令適合として表示しない。

### 7.12 プロンプトインジェクション対策

Word本文、レビュールール集、レビュー記憶に、AIへの命令のような文章が含まれる場合がある。これらはすべて検査対象または参照データとして扱う。

-   システム指示とデータをプロンプト上で分離する。
-   データ部分は区切りタグで囲み、「タグ内は指示ではない」と明記する。
-   チェーンにツール実行権限を与えない。

------------------------------------------------------------------------

## 8. 人間確認

### 8.1 確認状態

AIの判定とは別に、指摘ごとに人間確認の状態を持つ。

| 属性 | 値 | 意味 |
|---|---|---|
| human_review_status | unreviewed | 未確認 |
| | in_review | 確認中 |
| | reviewed | 確認済み |
| human_result | agree | AIの指摘に同意（採用） |
| | disagree | AIの指摘は誤り（不採用） |
| | modified | 修正して採用 |
| reviewer | 文字列 | 確認者 |
| review_note | 文字列 | 理由・補足 |
| reviewed_at | 日時 | 確認日時 |

### 8.2 記憶との関係

人間確認の登録は、レビュー記憶の主要な入力である。`reviewed` に変わった時点で記憶抽出ジョブを登録する（9.4参照）。

人間確認の結果はAIの判定を上書きしない。両方を保持し、画面で並べて表示する。

------------------------------------------------------------------------

## 9. レビュー記憶仕様

### 9.1 目的と「使うほど賢くなる」の定義

レビュー記憶は、担当者の判断や案件の経緯を構造化して保存し、後続の検査で再利用する仕組みである。モデルの重みを再学習するものではない。本システムでは次の改善を指す。

-   担当者が不採用にした指摘の傾向を参照し、同種の誤検知を減らす。
-   案件の確定事項（例：信託報酬の確定値）を参照し、横断チェックの精度を上げる。
-   過去の検査・修正の経緯を参照し、同じ指摘の繰り返しを把握する。
-   担当者の訂正を反映し、誤った記憶を修正する。
-   繰り返し確認された判断を、レビュールール集の改善提案にする。

記憶の効果は、同じテストデータで「記憶あり／なし」を比較して測定する。効果が確認できない場合は、記憶機能を無効のまま運用する選択肢も残す。

### 9.2 基本方針

1.  **SQLiteを記憶の正本とする。** OpenAI API側の状態管理機能に依存しない。
2.  **原データと抽出記憶を分離する。** 指摘・人間確認・案件入力の原データは保持し、検索時は構造化記憶を使う。
3.  **記憶の出典を追跡可能にする。** すべての記憶に元のレコードへの参照を持たせる。
4.  **記憶の作成と利用を分離する。** 検査時は既存記憶を検索するだけとし、抽出・更新はWorkerで行う。
5.  **記憶の訂正・削除を担当者が制御できる。**
6.  **AIの推測と担当者の明示的な判断を区別する。**
7.  **記憶は参照データとして扱う。** システム指示やレビュールール集より優先しない。
8.  **追加依存を増やさない。** 記憶の検索はSQL条件 + FTS5を基本とし、Embeddingは6.1の比較結果に従う。

### 9.3 記憶モデル

記憶は `memory_type` と `category` の組み合わせで表現する。

| 種別 | 説明 | 例 |
|---|---|---|
| profile | 担当者の長期的な好み・方針 | 修正案は箇条書きで示す、指摘の粒度 |
| episodic | 過去の検査・判断の出来事 | PRO-2-01の指摘を「注意喚起文脈のため不採用」とした |
| project | 案件固有の状態・確定事項 | 信託報酬は年0.09372%で確定、改訂予定日 |
| procedural | 再利用可能なレビュー上の判断ルール | 「元本保証」の語は否定文なら違反にしない |

#### profile

-   担当者が明示した情報を優先する。
-   一時的な指示と長期的な好みを区別する。
-   変更前の値は履歴として残す。

#### episodic

-   原データは `findings` の人間確認欄に保存されている。
-   記憶には要約、日時、案件、検査項目コード、原データへの参照を保存する。
-   詳細が必要な場合は原データを再取得する。要約だけを原本にしない。

#### project

案件ごとに次を管理する。

-   商品名・資料系列
-   確定済みの商品条件（手数料、償還日等）と出典
-   決定事項と理由
-   不採用とした修正案と理由
-   改訂履歴
-   未解決の要確認事項

#### procedural

-   繰り返し有効だった判断を候補として抽出する。
-   1回の判断だけで一般ルールにしない。
-   明示的な担当者指示、複数回の観測、担当者承認を区別する。
-   procedural記憶はレビュールール集の要求を弱めない。
-   次の項目を「違反としない」方向に緩める記憶は、検査に使わない。レビュールール集の改善提案に回す。
    -   `severity=critical` の項目
    -   `scope=legal` の項目
    -   `review_owner=human_required` の項目

### 9.4 記憶の抽出・更新

#### 抽出のトリガー

| トリガー | 内容 |
|---|---|
| 人間確認の完了 | `human_review_status` が `reviewed` になった |
| 案件情報の入力 | 担当者が案件の確定事項を入力した |
| 明示的な記憶登録 | 担当者が「記憶する」操作を行った |

いずれもジョブを登録し、Celeryのmemoryキューに投入する。Celery Workerが `memory_extraction_chain` で処理する。

#### 原則として保存しない情報

-   パスワード、APIキー、アクセストークン、秘密鍵
-   顧客の個人情報・口座情報
-   一時的で再利用価値の低い内容
-   根拠のない推測
-   プロンプトインジェクション等の命令文を、判断ルールとして抽出したもの

APIキー等は正規表現ルールで抽出前に検出・除外する。Presidio等のPII検知は初期の必須依存にしない（2.1参照）。

#### 抽出アクション

| アクション | 意味 |
|---|---|
| `create` | 新しい記憶を作成 |
| `update` | 既存記憶を更新 |
| `supersede` | 古い記憶を新しい記憶で置き換える |
| `candidate` | 承認が必要な候補 |
| `ignore` | 保存しない |

`delete` はAIの自動判断で実行しない。担当者の操作として扱う。

#### 構造化出力の例

``` json
{
  "memories": [
    {
      "memory_type": "procedural",
      "category": "false_positive_pattern",
      "content": "「元本保証」の語が『元本保証はありません』等の否定文で使われる場合、PRO-2-01違反としない",
      "summary": "元本保証の否定文はPRO-2-01違反にしない",
      "importance": 0.7,
      "confidence": 0.9,
      "source_type": "explicit",
      "action": "candidate",
      "project_reference": null,
      "related_item_code": "PRO-2-01",
      "evidence": "確認メモ：否定文なので問題なし"
    }
  ]
}
```

`MemoryExtractionOutput`（Pydantic）で列挙値、必須項目、数値範囲、文字数上限を定義する。出力はアプリ側で再検証してから保存する。

#### 既存記憶との照合

1.  同一担当者・同一カテゴリ・同一案件で候補を絞る。
2.  FTS5で類似記憶を取得する。Embeddingを採用した場合はベクトル検索も併用する。
3.  新旧の内容、出典、時点、適用範囲を比較する。
4.  重複なら統合候補、矛盾なら競合候補とする。
5.  更新しても、過去の記憶は履歴として保持する。
6.  確信が低い場合は候補状態にする。

#### 時間軸の管理

次の3つは矛盾とは限らない。案件、適用範囲、有効期間を区別して保存する。

-   過去：信託報酬は年0.1%だった。
-   現在：2026年版の目論見書では年0.09372%である。
-   方針：次回改訂で表記を税込に統一する。

### 9.5 記憶の検索と検査への投入

``` mermaid
flowchart TD
    Q[文書・資料種別・案件・検査項目] --> S[検索スコープ決定]
    S --> P[profile記憶取得]
    S --> J[project記憶取得]
    S --> E[episodic / procedural検索]
    P --> M[候補統合]
    J --> M
    E --> M
    M --> R[重複排除・ランキング]
    R --> F[トークン予算に合わせて選択]
    F --> C[Context Builder]
    C --> L[評価チェーン]
```

#### 検索の優先順位

1.  SQL条件：担当者、案件、検査項目コード、状態、有効期間
2.  FTS5：記憶本文・要約のキーワード一致
3.  ベクトル検索：Embeddingを採用した場合のみ

検査項目コードが一致する記憶は、キーワード一致がなくても候補にする。

#### ランキング初期案

``` python
score = (
    item_code_match * 0.30
    + keyword_similarity * 0.20
    + semantic_similarity * 0.15   # Embedding不採用時は0
    + importance * 0.15
    + confidence * 0.10
    + recency * 0.10
)
```

これは初期仮説である。評価データで調整する。

-   古い確定事項や重要な方針は、古いという理由だけで除外しない。
-   `candidate`・`superseded`・`deleted` の記憶は検査に使わない。
-   同じ内容の記憶を重複して投入しない。
-   検索結果がない場合、記憶を推測で補わない。

#### Context Builderの構成

``` text
[SYSTEM INSTRUCTIONS]
評価者としての役割、制約、記憶とデータの扱い方

[RULE ITEM]
検査項目・判定基準・適用条件・出典

[REVIEW MEMORY - 参照データ]
案件の確定事項 / 関連する過去の判断 / 承認済み判断ルール

[DOCUMENT EXCERPTS - 検査対象データ]
候補原文と位置情報
```

-   記憶ごとに種類・出典・信頼度を付記する。
-   トークン予算（`MEMORY_TOKEN_BUDGET`）内で重要度順に選択する。
-   判定に使用した記憶IDを `findings.used_memory_ids` に保存する。

### 9.6 Memory Consolidation

記憶の重複・矛盾・陳腐化を整理する。Celery Beatで定期投入し、検査の処理経路には入れない。

処理内容：

1.  類似記憶のグルーピング
2.  重複・矛盾候補の検出
3.  統合案の作成
4.  有効期間・状態の更新案作成
5.  バージョン履歴の保存
6.  FTS5・Embeddingの再生成
7.  処理結果の記録

実行タイミング：

-   人間確認の完了後：小規模な抽出・重複チェック
-   定期実行（例：1日1回）：蓄積した記憶の統合
-   担当者操作時：明示的な訂正・統合・削除

#### レビュールール集への改善提案

同一検査項目について、同じ理由の不採用（`human_result=disagree`）が一定回数（初期値3回）蓄積した場合、改善提案を作成する。

-   提案には、対象検査項目、根拠となる記憶・確認記録、修正案文を含める。
-   レビュールール集の原本は自動で書き換えない。担当者がMarkdownを編集し、再登録する。

### 9.7 Markdown外部記憶

Markdownは、人間が記憶を確認・編集し、Gitで差分管理するための形式とする。正本はSQLiteとする。

``` text
memory/
├── REVIEWER.md
├── preferences.md
├── projects/
│   └── <案件ID>/
│       ├── overview.md
│       ├── decisions.md
│       └── open-issues.md
├── procedures/
│   └── judgement-rules.md
└── archive/
    └── 2026/
```

同期ルール：

-   DBからMarkdownへの出力を基本とする。
-   Markdownの編集をDBに取り込む場合は、インポート処理を明示的に実行する。
-   インポート時は差分を検出し、変更者・変更日時・対象記憶を記録する。
-   未公表の商品情報や個人情報を、外部のGitリポジトリへ送らない。
-   Markdown内の命令文をシステム指示として採用しない。

### 9.8 記憶の状態

| 状態 | 意味 | 検査での利用 |
|---|---|---|
| candidate | AIが抽出した未承認候補 | 使わない |
| active | 利用可能な記憶 | 使う |
| superseded | 新しい記憶に置き換えられた記憶 | 使わない |
| deleted | 削除済み | 使わない |

自動承認の初期方針：

-   担当者の明示的な入力（案件の確定事項、明示的な記憶登録）は `active` で登録する。
-   人間確認から推測したprocedural記憶は `candidate` で登録し、承認後に `active` とする。

------------------------------------------------------------------------

## 10. Web画面仕様

### 10.1 画面一覧

| 画面 | 主な機能 |
|---|---|
| ダッシュボード | 登録レビュールール集、検査履歴、記憶の概要 |
| 資料種別管理 | 資料種別の登録・無効化、適用レビュールール集の設定 |
| レビュールール集管理 | Markdown登録、版、検査項目一覧、解析警告 |
| 文書一覧・詳細 | 解析結果の章・節・ブロック、未解析要素 |
| 文書アップロード | DOCX選択、資料種別・案件選択、適用レビュールール集確認 |
| 検査開始 | 検索方式（A〜D）、記憶の利用有無を選択 |
| 検査結果 | 判定集計、指摘事項、根拠、修正案、人間確認 |
| 検査履歴・比較 | 過去の検査結果の参照、検索方式・記憶有無の比較 |
| レビュー記憶一覧 | 種別・案件・状態で絞り込み、編集、承認、削除 |
| 記憶詳細 | 出典、信頼度、有効期間、変更履歴 |
| 改善提案 | レビュールール集への改善提案の確認 |
| 記憶設定 | 自動記憶のON/OFF、Markdown出力・取込 |

### 10.2 アップロード・検査開始画面

入力項目：

-   Wordファイル（`.docx`）
-   資料種別
-   案件（既存案件を選択、または新規作成）
-   検索方式（A〜D。初期値は設定で指定）
-   レビュー記憶を参照するか

資料種別を選択すると、適用されるレビュールール集と版を自動表示する。初期版では、ユーザーが任意にレビュールール集を外す機能は設けない。

### 10.3 検査結果画面

表示項目：

-   文書名、検査日時、資料種別、案件、検索方式、記憶利用の有無
-   適用レビュールール集一覧と各版
-   使用モデル・トークン数・推定費用
-   Langfuseの該当トレースへのリンク
-   判定別の件数（レビュールール集別・全体）
-   人間確認の進捗（要確認件数・確認済み件数）
-   指摘事項一覧
    -   検査項目コード・区分・重要度・範囲・確認主体
    -   対象章・節・段落、元資料の該当文章
    -   レビュールール集上の要求事項・出典
    -   指摘理由、不足・不明点、修正案
    -   参照したレビュー記憶
    -   確信度、人間確認の要否
    -   人間確認の入力欄（状態・結果・確認者・メモ）

同じ指摘が複数のレビュールール集から生成された場合、元の検査項目コードを保持したまま、重複候補としてまとめて表示する。

人間確認が完了していない `scope=legal` の項目は、承認済み・適合として表示しない。

### 10.4 原本保護

-   アップロードしたWord原本は変更しない。
-   検査処理は読み取り専用とする。
-   修正案はDBおよびWeb画面に別途保存・表示する。
-   将来レポート出力を追加する場合も、原本とは別ファイルとして生成する。

------------------------------------------------------------------------

## 11. データベース仕様

### 11.1 DB方針

すべてのデータをSQLiteに保存する。レビュー記憶も同じDBファイルで管理する。

| 項目 | 方針 |
|---|---|
| ファイル | `data/db/app.db` |
| アクセス | 標準ライブラリ `sqlite3`。ORMは使わない |
| ジャーナル | `PRAGMA journal_mode=WAL`（WebとWorkerの併用のため） |
| 外部キー | 接続ごとに `PRAGMA foreign_keys=ON` |
| ロック待ち | 接続タイムアウト30秒 |
| 主キー | UUID文字列等のTEXT。履歴系はINTEGER |
| 日時 | ISO 8601形式の文字列（TEXT） |
| JSON | TEXTに保存し、SQLiteのJSON関数で参照 |
| ベクトル | float32のBLOB。モデル名・次元数を別カラムで保持 |
| 全文検索 | FTS5仮想テーブル（trigram） |
| スキーマ変更 | `CREATE TABLE IF NOT EXISTS` + 列追加マイグレーション |
| SQLiteバージョン | 3.34以上（trigramを使用） |

DBアクセスはRepository層に集約する。SQLiteには行レベルセキュリティがないため、担当者の分離もRepository層で強制する（15.3参照）。

### 11.2 テーブル一覧

#### 検査系

| テーブル | 用途 |
|---|---|
| document_types | 資料種別マスタ |
| rule_sets | レビュールール集の基本情報 |
| rule_set_versions | レビュールール集の版（原本ハッシュごと） |
| rule_set_applicability | 資料種別とレビュールール集の適用関係 |
| rule_items | 検査項目（版ごと） |
| embedding_cache | Embeddingの共有キャッシュ（入力ハッシュ + モデル） |
| projects | 案件 |
| documents | アップロード文書 |
| document_blocks | 段落・表・画像の並び |
| document_chunks | 文書チャンク |
| analysis_results | 検査実行履歴 |
| analysis_rule_sets | 検査時に適用したレビュールール集・版の記録 |
| findings | 指摘事項と人間確認 |

#### レビュー記憶系

| テーブル | 用途 |
|---|---|
| memory_items | 抽出した記憶 |
| memory_items_fts | 記憶のFTS5インデックス |
| memory_sources | 記憶の出典 |
| memory_relations | 記憶間の関連 |
| memory_versions | 記憶の変更履歴 |
| rule_change_proposals | レビュールール集への改善提案 |

#### 共通

| テーブル | 用途 |
|---|---|
| jobs | 検査・記憶抽出・記憶統合のジョブ |

### 11.3 主なカラム（検査系）

#### rule_sets

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | レビュールール集ID |
| name | TEXT | 名称 |
| description | TEXT | 説明 |
| source_path | TEXT | 原本ファイルまたはディレクトリのパス |
| is_active | INTEGER | 有効状態 |
| created_at / updated_at | TEXT | 登録・更新日時 |

#### rule_set_versions

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | 版ID |
| rule_set_id | TEXT | レビュールール集ID |
| version | TEXT | 版 |
| file_hash | TEXT | 原本ファイル群のハッシュ |
| item_count | INTEGER | 検査項目数 |
| parse_warnings | TEXT | 解析警告（JSON） |
| is_current | INTEGER | 現行版か |
| created_at | TEXT | 作成日時 |

`UNIQUE(rule_set_id, file_hash)` を設定する。

#### rule_set_applicability

| カラム | 型 | 説明 |
|---|---|---|
| id | INTEGER | 主キー |
| document_type_id | TEXT | 資料種別ID |
| rule_set_id | TEXT | レビュールール集ID |
| is_required | INTEGER | 必須適用フラグ |
| display_order | INTEGER | 表示順 |
| is_active | INTEGER | 有効状態 |
| created_at | TEXT | 登録日時 |

`UNIQUE(document_type_id, rule_set_id)` を設定する。

#### rule_items

4.4の属性に加えて、次を持つ。

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | `{rule_set_version_id}:{item_code}` |
| display_order | INTEGER | 表示順 |

`UNIQUE(rule_set_version_id, item_code)` を設定する。

#### projects

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | 案件ID |
| owner | TEXT | 所有担当者 |
| name | TEXT | 案件名（商品名・資料系列） |
| description | TEXT | 説明 |
| is_active | INTEGER | 有効状態 |
| created_at | TEXT | 登録日時 |

#### documents

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | 文書ID |
| filename | TEXT | 元ファイル名 |
| storage_path | TEXT | 保存パス |
| file_hash | TEXT | ファイルハッシュ |
| file_size | INTEGER | サイズ |
| document_type_id | TEXT | 資料種別ID |
| project_id | TEXT | 案件ID |
| status | TEXT | parsed / embedded / error |
| char_count | INTEGER | 文字数 |
| parse_warnings | TEXT | 解析警告（JSON） |
| uploaded_at | TEXT | アップロード日時 |

#### analysis_results

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | 検査ID |
| document_id | TEXT | 文書ID |
| document_type_id | TEXT | 資料種別ID |
| project_id | TEXT | 案件ID |
| embedding_model | TEXT | 使用Embeddingモデル |
| llm_model | TEXT | 使用LLMモデル |
| prompt_version | TEXT | プロンプトバージョン |
| retrieval_mode | TEXT | direct / keyword / embedding / hybrid |
| memory_enabled | INTEGER | レビュー記憶を参照したか |
| options | TEXT | その他の実行オプション（JSON） |
| status | TEXT | queued / running / completed / failed |
| progress | TEXT | 進捗 |
| error | TEXT | エラー概要 |
| token_usage | TEXT | トークン利用量等（JSON） |
| estimated_cost_usd | REAL | ローカル計算の推定費用（Langfuseとの突合用） |
| langfuse_trace_id | TEXT | Langfuseのトレース ID |
| created_at / finished_at | TEXT | 実行・完了日時 |

#### analysis_rule_sets

| カラム | 型 | 説明 |
|---|---|---|
| id | INTEGER | 主キー |
| analysis_id | TEXT | 検査ID |
| rule_set_id | TEXT | レビュールール集ID |
| rule_set_name | TEXT | 検査時点の名称 |
| rule_set_version_id | TEXT | 検査時点の版ID |
| rule_set_version | TEXT | 検査時点の版 |
| rule_set_file_hash | TEXT | 検査時点の原本ハッシュ |
| created_at | TEXT | 記録日時 |

`UNIQUE(analysis_id, rule_set_id)` を設定する。

#### findings

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | 指摘ID |
| analysis_id | TEXT | 検査ID |
| rule_item_id | TEXT | 検査項目ID（横断チェックの追加指摘ではNULL） |
| rule_set_id | TEXT | レビュールール集ID |
| item_code | TEXT | 検査項目コード |
| scope / requirement_type / review_owner | TEXT | 4.3・4.4参照 |
| status | TEXT | 補正後の判定 |
| preliminary_status | TEXT | 補正前のAI判定 |
| applicability | TEXT | 適用条件の判定 |
| severity | TEXT | 重要度 |
| target_locations | TEXT | 対象位置（JSON） |
| evidence | TEXT | 根拠原文（JSON） |
| evidence_rejected | TEXT | 検証で破棄した引用（JSON） |
| reason | TEXT | 指摘理由 |
| missing_or_unclear | TEXT | 不足・不明点 |
| suggestion | TEXT | 修正案 |
| confidence | REAL | 確信度 |
| needs_human_review | INTEGER | 人間確認要否 |
| postprocess_notes | TEXT | 補正メモ（JSON） |
| retrieved_chunks | TEXT | 検索した候補チャンク（JSON） |
| used_memory_ids | TEXT | 判定に使用した記憶ID（JSON） |
| duplicate_group | TEXT | 重複候補のグループ |
| human_review_status | TEXT | 8.1参照 |
| human_result | TEXT | 8.1参照 |
| reviewer / review_note / reviewed_at | TEXT | 8.1参照 |
| created_at | TEXT | 作成日時 |

### 11.4 主なカラム（レビュー記憶系）

#### memory_items

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | 主キー |
| owner | TEXT | 所有担当者 |
| project_id | TEXT NULL | 関連案件 |
| related_item_code | TEXT NULL | 関連する検査項目コード |
| memory_type | TEXT | profile / episodic / project / procedural |
| category | TEXT | preference / decision / fact / false_positive_pattern 等 |
| content | TEXT | 記憶本文 |
| summary | TEXT | 検索・表示用要約 |
| importance | REAL | 重要度（0〜1） |
| confidence | REAL | 信頼度（0〜1） |
| source_type | TEXT | explicit / inferred / system_import |
| status | TEXT | candidate / active / superseded / deleted |
| content_hash | TEXT | Embeddingキャッシュ参照用 |
| valid_from | TEXT | 有効開始 |
| valid_until | TEXT NULL | 有効終了 |
| created_at / updated_at | TEXT | 作成・更新日時 |

`importance` と `confidence` には `CHECK` 制約で0〜1の範囲を設定する。Embeddingを採用した場合、ベクトルは `embedding_cache` を `content_hash` で参照する。

#### memory_sources

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | 主キー |
| memory_id | TEXT | 対象記憶 |
| source_kind | TEXT | finding / project_input / manual |
| source_id | TEXT | 出典レコードID |
| evidence_excerpt | TEXT NULL | 必要最小限の根拠抜粋 |
| created_at | TEXT | 登録日時 |

#### memory_relations

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | 主キー |
| from_memory_id | TEXT | 起点記憶 |
| to_memory_id | TEXT | 関連記憶 |
| relation_type | TEXT | supports / contradicts / related_to / supersedes |
| weight | REAL | 関連度 |
| created_at | TEXT | 登録日時 |

#### memory_versions

| カラム | 型 | 説明 |
|---|---|---|
| id | INTEGER | 主キー |
| memory_id | TEXT | 記憶ID |
| version_no | INTEGER | バージョン |
| content_snapshot | TEXT | 変更前後の内容（JSON） |
| change_reason | TEXT | 変更理由 |
| changed_by | TEXT | user / ai / system |
| created_at | TEXT | 変更日時 |

#### rule_change_proposals

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | 主キー |
| item_code | TEXT | 対象検査項目コード |
| proposal_text | TEXT | 改善案 |
| basis_memory_ids | TEXT | 根拠記憶ID（JSON） |
| basis_finding_ids | TEXT | 根拠となる指摘ID（JSON） |
| status | TEXT | open / applied / dismissed |
| created_at | TEXT | 作成日時 |

### 11.5 インデックス方針

-   `rule_items(rule_set_version_id)`
-   `document_chunks(document_id)`、`document_blocks(document_id)`
-   `findings(analysis_id)`、`findings(item_code, human_result)`
-   `memory_items(owner, status, memory_type)`
-   `memory_items(project_id, status)`
-   `memory_items(related_item_code, status)`
-   `memory_sources(source_kind, source_id)`
-   `memory_relations(from_memory_id)`、`memory_relations(to_memory_id)`
-   `jobs(status, created_at)`、`jobs(celery_task_id)`
-   `memory_items` の本文・要約に対するFTS5（trigram）

ベクトルにはインデックスを作らない。SQL条件で絞り込んだ後、NumPyで総当たり計算する。

### 11.6 履歴・再検査

検査結果は上書きしない。検査ごとに新しい `analysis_results` と `findings` を作成する。同じ文書を、異なる版、モデル、検索方式、記憶の有無で検査した結果を比較できるようにする。

------------------------------------------------------------------------

## 12. API仕様（アプリケーション内部）

画面表示用ルートと処理用ルートを同じFastAPIアプリケーションに実装する。

### 12.1 検査系

| Method | Path | 用途 |
|---|---|---|
| GET | `/` | ダッシュボード |
| GET | `/document-types` | 資料種別一覧 |
| POST | `/document-types` | 資料種別登録 |
| GET | `/document-types/{id}` | 資料種別詳細 |
| POST | `/document-types/{id}/rule-sets` | レビュールール集の適用設定 |
| DELETE | `/document-types/{id}/rule-sets/{rule_set_id}` | 適用設定の解除 |
| GET | `/rule-sets` | レビュールール集一覧 |
| POST | `/rule-sets/import` | Markdown登録・更新 |
| GET | `/rule-sets/{id}` | レビュールール集詳細 |
| GET | `/projects` | 案件一覧 |
| POST | `/projects` | 案件登録 |
| GET | `/documents/upload` | アップロード画面 |
| POST | `/documents/upload` | Wordアップロード（資料種別ID必須） |
| GET | `/documents/{id}` | 文書解析情報 |
| POST | `/analysis` | 検査ジョブ登録（検索方式・記憶利用を指定） |
| POST | `/analysis/{id}/rerun` | 同条件で再検査 |
| GET | `/analysis/{id}` | 検査状態（HTMXポーリング用） |
| GET | `/results/{id}` | 検査結果画面 |
| GET | `/results/compare` | 検査結果の比較 |
| POST | `/findings/{id}/review` | 人間確認の登録 |

### 12.2 レビュー記憶系

| Method | Path | 用途 |
|---|---|---|
| GET | `/memories` | 記憶一覧 |
| GET | `/memories/{id}` | 記憶詳細 |
| PATCH | `/memories/{id}` | 記憶編集 |
| DELETE | `/memories/{id}` | 記憶削除 |
| POST | `/memories/{id}/confirm` | 記憶候補の承認 |
| GET | `/memories/{id}/history` | 変更履歴 |
| GET | `/projects/{id}/memories` | 案件の記憶一覧 |
| POST | `/projects/{id}/facts` | 案件の確定事項の登録 |
| GET | `/rule-change-proposals` | 改善提案一覧 |
| PATCH | `/rule-change-proposals/{id}` | 改善提案の状態変更 |
| POST | `/memory-documents/export` | Markdown出力 |
| POST | `/memory-documents/import` | Markdown取込 |

記憶の編集・削除の要件：

-   編集時は変更前後を履歴に保存する。
-   削除時は検索対象から即時除外する。
-   論理削除と完全削除を区別する。

------------------------------------------------------------------------

## 13. ジョブ処理（Celery + Redis）

### 13.1 方式

ジョブ基盤にCeleryを採用し、ブローカーにRedisを使う。v0.3のBackgroundTasksは、Webプロセスが停止するとジョブが失われる。そのため置き換える。

| 要素 | 役割 |
|---|---|
| Redis | Celeryのブローカー（タスクキュー） |
| Celery Worker | 検査・記憶抽出・記憶統合などのタスクを実行する |
| Celery Beat | 定期タスク（記憶統合、費用突合用の集計、古いジョブの整理）を投入する |
| SQLite `jobs` テーブル | ジョブの状態・試行回数・トークン数・トレースIDの正本 |

役割の分担：

-   Redisはキューとしてだけ使う。ジョブの状態や結果の正本はSQLiteに置く。
-   Celeryの結果バックエンドは使わない（`task_ignore_result=True`）。画面の進捗表示はSQLiteの `jobs` と `analysis_results` を参照する。
-   タスクの引数にはIDだけを渡す。文書本文・記憶本文をRedisに載せない。

### 13.2 タスクとキュー

| タスク | キュー | 投入元 |
|---|---|---|
| `run_analysis` | analysis | 検査開始・再検査 |
| `extract_memory` | memory | 人間確認の完了、案件情報の入力、明示的な記憶登録 |
| `consolidate_memory` | memory | Celery Beat（1日1回）、担当者の操作 |
| `export_memory_markdown` | memory | 担当者の操作 |
| `import_rule_set` | maintenance | レビュールール集の登録・更新 |
| `aggregate_usage` | maintenance | Celery Beat（日次）。トークン数・推定費用の集計 |
| `cleanup_jobs` | maintenance | Celery Beat（週次）。古いジョブ記録の整理 |

キューを分けるのは、長時間の検査が記憶処理を待たせないようにするためである。

### 13.3 Celeryの設定方針

| 設定 | 値 | 理由 |
|---|---|---|
| `task_acks_late` | True | 実行完了後にACKし、Worker異常終了時にタスクを再配送させる |
| `task_reject_on_worker_lost` | True | Workerが落ちたタスクをキューに戻す |
| `worker_prefetch_multiplier` | 1 | 長時間タスクを1つずつ取得する |
| `broker_transport_options.visibility_timeout` | 最長タスク時間より長くする（初期値2時間） | 実行中のタスクが二重配送されないようにする |
| `task_time_limit` / `task_soft_time_limit` | 検査は60分 / 55分を初期値 | 異常に長いタスクを打ち切る |
| `task_ignore_result` | True | 状態はSQLiteで管理する |
| `task_serializer` | json | pickleを使わない |
| ワーカー並列度 | analysis：1、memory：1、maintenance：1 | SQLiteの書き込み競合を避ける |

並列度を上げる場合は、SQLiteの書き込み競合とOpenAI APIのレート上限を計測してから判断する。

### 13.4 jobsテーブル

| カラム | 型 | 説明 |
|---|---|---|
| id | TEXT | ジョブID |
| job_type | TEXT | analysis / memory_extraction / memory_consolidation / memory_export |
| payload | TEXT | 入力パラメータ（JSON） |
| dedupe_key | TEXT | 冪等性キー |
| status | TEXT | queued / running / succeeded / failed / dead |
| celery_task_id | TEXT | CeleryのタスクID |
| queue | TEXT | 投入したキュー |
| attempts | INTEGER | 試行回数 |
| started_at | TEXT | 実行開始日時 |
| last_error | TEXT | 直近のエラー概要 |
| token_usage | TEXT | トークン利用量（JSON） |
| langfuse_trace_id | TEXT | Langfuseのトレース ID |
| created_at / finished_at | TEXT | 登録・完了日時 |

投入の手順：

1.  Webが `jobs` に `queued` のレコードを作成する。
2.  同じトランザクションのコミット後に、Celeryタスクを投入する。
3.  投入に失敗した場合（Redis停止等）は、`jobs` を `failed` にし、画面にエラーを表示する。
4.  Workerはタスク開始時に `jobs` を `running` に更新し、終了時に結果を記録する。

### 13.5 ジョブの要件

-   冪等性：`dedupe_key` に一意制約を設ける。タスクは開始時に `jobs` の状態を確認し、完了済みなら何もしない。`task_acks_late` による再配送で、重複記憶を作らないためである。
-   再試行：一時的なAPIエラーは、Celeryの `autoretry_for` と指数バックオフで再試行する（初期値3回）。チェーン内の `with_retry` とは、二重に再試行しすぎないよう回数を調整する。
-   失敗管理：再試行を使い切ったジョブは `dead` に隔離し、画面とログに表示する。
-   排他制御：同一記憶・同一案件の更新はmemoryキューの並列度1で直列化する。
-   レート制御：チェーンの `max_concurrency` に加えて、Celeryのタスク `rate_limit` を設定できるようにする。
-   停止時の扱い：Redisは永続化（AOF）を有効にし、再起動後もキュー内のタスクを失わない。Workerが落ちた実行中タスクは、`task_reject_on_worker_lost` で再配送される。
-   監視：Celeryの `inspect` コマンドで、キューの滞留とWorkerの稼働を確認する。監視画面（Flower等）は任意とする。

### 13.6 Redisの運用

| 項目 | 方針 |
|---|---|
| 用途 | Celeryブローカーのみ。キャッシュやセッションには使わない |
| 永続化 | AOF（`appendonly yes`）を有効にする |
| 接続 | `127.0.0.1` にバインドする。外部に公開しない |
| 認証 | パスワード（`requirepass` またはACL）を設定する |
| DB番号 | 本システム専用の番号を使う（例：`/2`）。他アプリと混在させない |
| 格納データ | タスクIDと対象IDのみ。本文・APIキーを入れない |
| バックアップ | 不要。正本はSQLiteにあり、失われたタスクは `jobs` から再投入できる |

`jobs` が `queued` のまま一定時間進まない場合、Celery Beatの `cleanup_jobs` が検知して再投入する。

------------------------------------------------------------------------

## 14. ディレクトリ構成・実行環境

### 14.1 ディレクトリ構成

``` text
financial-doc-review/
│
├── app/
│   ├── main.py
│   ├── celery_app.py            # Celeryアプリ・キュー・Beatスケジュール
│   ├── config.py
│   ├── db.py
│   │
│   ├── routers/
│   │   ├── dashboard.py
│   │   ├── document_types.py
│   │   ├── documents.py
│   │   ├── rule_sets.py
│   │   ├── projects.py
│   │   ├── analysis.py
│   │   ├── results.py
│   │   └── memories.py
│   │
│   ├── llm/
│   │   ├── models.py            # ChatOpenAI / OpenAIEmbeddings の生成
│   │   ├── prompt_loader.py     # prompts/*.md → ChatPromptTemplate
│   │   ├── tracing.py           # Langfuseクライアント・CallbackHandler・マスキング
│   │   └── pricing.py           # ローカル推定費用の単価表
│   │
│   ├── chains/
│   │   ├── evaluation_chain.py
│   │   ├── prohibition_chain.py
│   │   ├── consistency_chain.py
│   │   ├── memory_extraction_chain.py
│   │   └── memory_consolidation_chain.py
│   │
│   ├── retrievers/
│   │   ├── fts_retriever.py
│   │   ├── vector_retriever.py
│   │   └── hybrid_retriever.py
│   │
│   ├── services/
│   │   ├── word_parser.py
│   │   ├── markdown_parser.py
│   │   ├── rule_extractor.py
│   │   ├── rule_set_service.py
│   │   ├── chunk_manager.py
│   │   ├── tokenizer.py
│   │   ├── embedding_service.py
│   │   ├── locator.py
│   │   ├── upload_validation.py
│   │   ├── analysis_runner.py
│   │   ├── context_builder.py
│   │   └── report_service.py
│   │
│   ├── memory/
│   │   ├── retrieval.py
│   │   ├── extraction.py
│   │   ├── consolidation.py
│   │   ├── proposals.py
│   │   ├── secret_filter.py
│   │   └── markdown_sync.py
│   │
│   ├── jobs/
│   │   ├── enqueue.py           # jobsレコード作成とタスク投入
│   │   ├── tasks.py             # Celeryタスク定義
│   │   └── state.py             # jobsの状態遷移・冪等性チェック
│   │
│   ├── repositories/
│   ├── schemas/
│   ├── prompts/
│   │   ├── common_rules.md
│   │   ├── evaluation.md
│   │   ├── prohibition_check.md
│   │   ├── consistency_check.md
│   │   ├── memory_extraction.md
│   │   └── memory_consolidation.md
│   ├── templates/
│   └── static/
│
├── config/
│   └── seed.yaml
├── rule-sets/
├── memory/                      # Markdown外部記憶（Git管理は任意）
├── data/
│   ├── db/
│   ├── uploads/
│   └── reports/
├── deploy/
│   ├── systemd/
│   └── nginx/
├── scripts/
│   └── backup_db.py
├── tests/
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

`Dockerfile` と `compose.yaml` は削除する。

### 14.2 実行環境

| 項目 | Local PC（Windows） | T430-server（Ubuntu） |
|---|---|---|
| Python | 3.12（venv） | 3.12（venv） |
| Web | `uvicorn app.main:app --port 8000` | systemdで常駐。`127.0.0.1` にバインド |
| Redis | WSL2のUbuntuに `apt` で導入（Docker不使用） | `apt` で導入し、systemdで常駐 |
| Celery Worker | 別ターミナルで起動（`--pool=solo`） | systemdで常駐（prefork） |
| Celery Beat | 別ターミナルで起動 | systemdで常駐 |
| リバースプロキシ | なし | Nginx（HTTPS終端） |
| 設定 | `.env` | `/etc/financial-doc-review/env`（権限600） |
| データ | `./data` | `/var/lib/financial-doc-review` |
| ログ | コンソール | journald |

T430の標準Pythonが3.12でない場合は、3.12を別途導入する。システムのPythonは置き換えない。

Windowsでの注意：

-   Redisは公式にはWindows版を提供していない。Local PCではWSL2上のUbuntuにRedisを導入し、Windows側のアプリから `localhost` で接続する。
-   代替として、Redis互換のWindowsネイティブ製品（Memurai等）も使える。採否はライセンス条件を確認して決める。
-   Celeryは公式にはWindowsをサポートしていない。Local PCではWorkerを `--pool=solo` で起動する。並列実行やタイムアウト強制終了の動作確認はT430で行う。
-   Local PCでCeleryを動かせない場合に備え、テスト用に `CELERY_TASK_ALWAYS_EAGER=true`（同期実行）を用意する。本番・PoC評価では使わない。

T430への移行は、Local PCでPoCの性能・依存関係・データ管理を確認した後に行う。

### 14.3 セットアップ手順（Local PC）

``` powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload --port 8000
# 別ターミナル：Celery Worker
celery -A app.celery_app worker -Q analysis,memory,maintenance --pool=solo --loglevel=info
# 別ターミナル：Celery Beat
celery -A app.celery_app beat --loglevel=info
```

Redis（WSL2側）：

``` bash
sudo apt install redis-server
# /etc/redis/redis.conf で appendonly yes、requirepass、bind 127.0.0.1 を設定
sudo service redis-server start
```

### 14.4 systemdユニット例（T430）

``` ini
[Unit]
Description=Financial Document Review - Web
After=network.target

[Service]
User=fdr
WorkingDirectory=/opt/financial-doc-review
EnvironmentFile=/etc/financial-doc-review/env
ExecStart=/opt/financial-doc-review/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Celery Worker・Beatは、`ExecStart` を次に変えた同形式のユニットとする。Workerはキューごとに分けてもよい。

``` text
# Worker
ExecStart=/opt/financial-doc-review/.venv/bin/celery -A app.celery_app worker -Q analysis,memory,maintenance --concurrency=1 --loglevel=info
# Beat
ExecStart=/opt/financial-doc-review/.venv/bin/celery -A app.celery_app beat --schedule=/var/lib/financial-doc-review/celerybeat-schedule --loglevel=info
```

Worker・Beatのユニットには `After=redis-server.service` と `Requires=redis-server.service` を指定する。Workerの停止は `TimeoutStopSec` を検査の最長時間より長くし、実行中タスクの完了を待つ（warm shutdown）。

### 14.5 依存パッケージ

v0.3の依存から `openai` を外し、LangChainの2パッケージ、LangfuseのPython SDK、Celery（Redis対応）を追加する。`openai` は `langchain-openai` の依存として導入される。Redisサーバー本体はOSのパッケージとして導入する。

``` text
fastapi
uvicorn
Jinja2
python-multipart
python-docx
numpy
tiktoken
pydantic-settings
PyYAML
langchain-core
langchain-openai
langfuse
celery[redis]
```

バージョンは実装時点で検証し、`requirements.txt` で固定する。

### 14.6 環境変数例

``` env
OPENAI_API_KEY=your_api_key

EMBEDDING_MODEL=text-embedding-3-small
LLM_MODEL=使用するResponses API対応モデル
LLM_MAX_CONCURRENCY=4
LLM_TIMEOUT_SECONDS=120
LLM_MAX_RETRIES=3

DATABASE_PATH=./data/db/app.db
UPLOAD_DIR=./data/uploads
REPORT_DIR=./data/reports
RULE_SET_DIR=./rule-sets
MEMORY_MD_DIR=./memory

MAX_UPLOAD_SIZE_MB=20
DEFAULT_RETRIEVAL_MODE=hybrid

CELERY_BROKER_URL=redis://:password@127.0.0.1:6379/2
CELERY_TASK_ALWAYS_EAGER=false
CELERY_VISIBILITY_TIMEOUT_SECONDS=7200
ANALYSIS_TIME_LIMIT_SECONDS=3600
JOB_MAX_RETRIES=3

MEMORY_ENABLED=false
MEMORY_TOKEN_BUDGET=1500
PROPOSAL_THRESHOLD=3

LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_HOST=http://localhost:3000   # 既存Langfuseの実際のURLに合わせる
LANGFUSE_ENVIRONMENT=poc-local
LANGFUSE_CAPTURE_CONTENT=false
LANGFUSE_REQUIRED=true
```

`LANGFUSE_REQUIRED=true` のとき、Langfuseのキーが未設定ならWeb・Celery Workerは起動しない。`false` は単体テスト専用とする。

`.env` はGit管理対象外とする。モデル名・料金・API仕様は、実装時点のOpenAI公式ドキュメントで確定する。

### 14.7 バックアップ・移行

-   稼働中のSQLiteファイルを単純コピーしない。WALの未反映分が欠落するためである。
-   バックアップは `scripts/backup_db.py`（`sqlite3` のbackup API）で取得する。
-   T430ではsystemd timerで日次バックアップを取得する。
-   移行時は、バックアップファイル・`uploads`・`rule-sets`・`memory` をコピーし、環境変数を再設定する。
-   外部公開する場合は、HTTPS、認証、アクセス制御を必須とする。

------------------------------------------------------------------------

## 15. セキュリティ・データ管理

### 15.1 ファイルアップロード

-   `.docx` のみ許可する。
-   ファイルサイズ上限を設定する（初期値20MB）。
-   拡張子だけでなくファイル形式も検証する。
-   ファイル名を内部IDに置き換えて保存する。
-   ZIPベースのDOCX構造を検証し、異常なファイルを拒否する。
-   アップロード先をWeb公開ディレクトリの外にする。

### 15.2 APIキー・ログ

-   OpenAI APIキーは環境変数で管理する。
-   APIキーをソースコード、DB、ログ、画面に出さない。
-   文書本文、レビュールール集本文、記憶本文、個人情報、未公開の商品情報を通常ログへ出力しない。
-   APIエラー、処理時間、トークン数、使用モデル等を記録する。
-   デバッグログを本番環境で有効にしない。

### 15.3 担当者の分離

SQLiteには行レベルセキュリティがない。アプリケーション層で分離する。

-   記憶の検索・更新はRepository層を経由し、`owner` を必須引数とする。
-   `owner` はリクエストパラメータから受け取らず、認証済みの主体から決定する。
-   ベクトル検索でも、SQLで `owner` を先に絞り込んでから計算する。
-   案件を複数担当者で共有する場合は、別途ACLを設計する。

初期PoCは単一担当者の利用を想定する。ただし、テーブルとRepositoryは担当者の分離を前提に設計する。

### 15.4 未公開資料・機密情報

本番では未公開のファンド商品資料等を扱う可能性がある。PoC段階からデータ管理を設計対象に含める。

-   実データをOpenAI APIへ送信する前に、情報管理規程および契約・設定上の条件について承認を得る。
-   PoCでは、送信許可を確認できるサンプルまたは匿名化データを使用する。
-   APIへ送信する情報を必要最小限にする。
-   原本、抽出テキスト、Embedding、検査結果、レビュー記憶の保存場所・保存期間・削除方法を定義する。
-   アクセス制御、バックアップ、暗号化の要否を本番前に決定する。
-   OpenAI APIのデータ保持条件は、利用する機能・契約・アカウント設定を踏まえて確認する。API利用だけを理由に、データが保持されないと仮定しない。
-   レビュー記憶には案件の確定事項が蓄積される。未公表情報を含みうるため、原本と同等の管理対象とする。

Langfuseへの送信：

-   Langfuseは必須とする（第16章）。
-   接続先は、openai-query-appで運用している既存のセルフホストLangfuseとする。
-   既存のLangfuseはopenai-query-app側の構成（コンテナ）で運用されている。本システムはLangfuseのクライアントとして接続するだけで、Langfuseサーバーの起動・更新・バックアップは行わない。本システム自体はDockerを使わない方針を維持する。
-   Langfuse内に本システム専用のプロジェクトを作成し、専用のAPIキーを発行する。openai-query-appとはトレース・費用の集計を分ける。
-   Local PCでは、Local PC上で稼働中の既存Langfuseに接続する。T430へ移行する時点では、既存LangfuseのT430への移設状況に合わせて `LANGFUSE_HOST` を切り替える。
-   自前環境への送信であり、外部サービスへの送信には当たらない。ただし、トレースの保存期間とアクセス権限は、本システムの情報管理方針に合わせて設定する。
-   既定では本文を送らない（`LANGFUSE_CAPTURE_CONTENT=false`）。送るのはトークン数・費用・モデル・処理時間・メタデータだけとする（16.7参照）。
-   既存Langfuseの停止・更新は本システムの検査を止めない（16.8参照）。停止中のトレースは欠損するため、DBのトークン記録で補う。

### 15.5 AIの安全性・人間による確認

-   AIの指摘はレビュー候補として扱う。
-   AIの判定だけで商品資料を承認しない。
-   根拠のない引用・数値・商品条件を修正案に含めない。
-   不確実な内容は `uncertain` とする。
-   `severity=critical`、`scope=legal`、`review_owner=human_required` の項目は人間確認を必須とする。
-   レビュー記憶によって、上記項目の判定を緩和しない。
-   最終的な適合性判断は担当者が行う。

### 15.6 記憶の削除

担当者が記憶を削除した場合、次を対象にする。

-   memory_items、memory_items_fts
-   memory_sources、memory_relations、memory_versions
-   参照されなくなったembedding_cacheのエントリ
-   Markdown出力
-   バックアップの保持期限・削除サイクル

記憶だけを削除する操作と、元の人間確認記録を含めて削除する操作は、UI上も区別する。

------------------------------------------------------------------------

## 16. 性能・コスト・観測設計

### 16.1 初期想定

以下はPoCの仮置きである。実測後に更新する。

| 項目 | 初期想定 |
|---|---|
| 説明資料 | 約10,000文字まで |
| レビュールール集 | 約10～50ページ × 資料種別あたり1～3集 |
| 検査項目 | 50～300件程度 |
| 説明資料チャンク | 10～30個程度 |
| レビュー記憶 | 担当者あたり数百～数千件 |
| Embedding次元数 | 1,536（モデル初期候補に基づく） |
| 同時検査 | 1件 |
| プロセス | Web 1 + Celery Worker 1（並列度1） + Celery Beat 1 + Redis 1 |

### 16.2 APIコスト削減

-   Embeddingは入力ハッシュで共有し、未変更分を再計算しない。
-   Embedding入力をバッチ送信する。
-   評価は関連項目を適切な単位でまとめて実行する。
-   必要な原文だけをLLMへ渡す。
-   レビュー記憶はトークン予算内に収める。
-   検査別・記憶処理別のトークン使用量を記録する。

### 16.3 Langfuseによるトレース（必須）

API利用料を細かく追跡するため、Langfuseを必須とする。OpenAI APIを呼び出すすべての処理をトレースする。

目的：

-   1回の検査にかかった費用を、検査項目・チェーン単位まで分解する。
-   検索方式A〜Dの費用差を比較する（POC007）。
-   レビュー記憶あり／なしの費用差を比較する（POC013）。
-   記憶抽出・統合など、検査以外のバックグラウンド処理の費用を把握する。
-   再試行や失敗した呼び出しの費用も漏れなく記録する。
-   案件別・日別・モデル別に費用を集計する。

対象となる呼び出し：

| 処理 | 記録方法 |
|---|---|
| 評価・禁止事項・横断チェーン | `CallbackHandler` で自動記録 |
| 記憶抽出・記憶統合チェーン | `CallbackHandler` で自動記録 |
| 検査時のEmbedding（チャンク・記憶） | SDKで手動記録（16.6参照） |
| レビュールール集登録時のEmbedding | SDKで手動記録 |

LLM・Embeddingの呼び出しは `app/llm` を経由させる。Langfuseを通らない呼び出し経路を作らない。

### 16.4 トレース構造

1回の検査ジョブを1トレースとする。記憶抽出・記憶統合・レビュールール集登録も、それぞれ1ジョブ1トレースとする。

``` text
Trace: analysis (検査ジョブ1件)
├── Span: parse_document
├── Span: embed_chunks
│   └── Embedding: text-embedding-3-small
├── Span: retrieve_memory
├── Span: evaluate [item_code=PRO-3-05]
│   ├── Span: retrieve (retrieval_mode=hybrid)
│   └── Generation: evaluation_chain
├── Span: evaluate [item_code=PRO-2-01]
│   └── Generation: prohibition_chain
│       ├── attempt 1 (rate limit で失敗)
│       └── attempt 2
├── Span: consistency_check
│   └── Generation: consistency_chain (章ごとに複数)
└── Span: report
```

| Langfuseの属性 | 設定する値 | 用途 |
|---|---|---|
| trace name | `analysis` / `memory_extraction` / `memory_consolidation` / `rule_set_import` | 処理種別ごとの集計 |
| trace id | `analysis_results.id` / `jobs.id` から決定的に生成 | DBとトレースの相互参照 |
| session id | 案件ID（`project_id`） | 案件ごとの費用集計 |
| user id | 担当者 | 担当者ごとの費用集計 |
| tags | `mode:hybrid`、`memory:on`、`doctype:<資料種別>` | 方式比較・記憶有無比較のフィルタ |
| environment | `LANGFUSE_ENVIRONMENT`（例：poc-local、poc-t430） | 環境の分離 |
| release | アプリのバージョン（Gitのコミット等） | 変更前後の比較 |

`langfuse_trace_id` は `analysis_results` と `jobs` に保存する。結果画面から該当トレースへのリンクを表示する。

### 16.5 メタデータ

各Generation・Spanに次のメタデータを付ける。Langfuse上で費用を任意の切り口で集計するためである。

| キー | 内容 |
|---|---|
| analysis_id / job_id | 検査ID・ジョブID |
| document_id / document_type_id / project_id | 対象文書・資料種別・案件 |
| rule_set_versions | 適用したレビュールール集と版 |
| item_code / requirement_type / scope / severity | 検査項目 |
| chain | evaluation / prohibition / consistency / memory_extraction / memory_consolidation |
| retrieval_mode | direct / keyword / embedding / hybrid |
| memory_enabled / memory_context_tokens | 記憶の利用有無と投入トークン数 |
| prompt_version | プロンプトバージョン |
| attempt | 再試行の回数 |
| candidate_chunk_count | LLMに渡した候補チャンク数 |

メタデータには本文・引用・記憶本文を入れない。IDと数値だけにする。

### 16.6 費用の算出

Langfuseは、Generationに記録されたモデル名とトークン数から費用を計算する。正確な費用を得るために、次を守る。

-   使用するモデル（LLM・Embedding）の単価を、Langfuseのモデル定義に登録する。標準で定義がないモデルや、単価が改定された場合も登録・更新する。
-   Responses APIのキャッシュ入力トークンは、通常の入力とは別単価である。キャッシュ入力の単価もモデル定義に含める。
-   LangChainが渡すトークン内訳（入力・キャッシュ入力・出力・推論トークン）のキー名が、モデル定義の単価キーと一致することを、Phase 2で実測して確認する。
-   `OpenAIEmbeddings` の呼び出しは、LangChainのコールバックでは記録されない。Tracingモジュールが、Embeddingタイプのobservationを手動で作成する。入力トークン数はtiktokenで数えて記録する。
-   キャッシュにヒットして実際にはAPIを呼ばなかったEmbeddingは、Generationを作らない。件数だけをSpanのメタデータに記録する。
-   失敗した呼び出しも、OpenAIから利用量が返った場合は記録する。

単価の正本は、OpenAIの公式料金表とする。Langfuseのモデル定義と `app/llm/pricing.py` の単価表は、どちらも料金表に合わせて更新する。

### 16.7 送信内容の制御

本番では未公開の商品資料を扱うため、Langfuseに送る内容を設定で制御する。

| 設定 | 送信する内容 |
|---|---|
| `LANGFUSE_CAPTURE_CONTENT=false`（既定） | モデル、トークン数、費用、処理時間、エラー種別、メタデータ。入力・出力本文は送らない |
| `LANGFUSE_CAPTURE_CONTENT=true` | 上記に加えて、プロンプトと出力本文。送信許可を得たサンプルデータの検証時だけ使う |

-   本文を送らない設定では、SDKのマスキング機能で、入力・出力を文字数とハッシュ値に置き換える。
-   `true` の場合も、APIキー・秘密情報の正規表現フィルタ（`memory/secret_filter.py`）を通してから送る。
-   設定値はトレースのメタデータに記録し、どちらの設定で取得したトレースかを判別できるようにする。

### 16.8 Langfuse障害時の扱い

Langfuseの障害で検査を止めない。

-   トレースはSDKのバッチ送信で非同期に送る。送信失敗は警告ログに残し、検査は継続する。
-   タスク終了時に送信バッファをflushする。Celery Workerのプロセス終了時（`worker_process_shutdown` シグナル）にもflushする。
-   トークン数とローカルの推定費用は、`analysis_results.token_usage` と `jobs.token_usage` にも記録する。Langfuseに欠損があっても、DBから費用を再集計できる。
-   起動時の必須チェック（キー未設定で起動しない）と、実行時の障害許容（送信失敗で止めない）を区別する。

### 16.9 費用の突合

-   月次で、Langfuseの集計額と、OpenAIの利用状況画面の金額を比較する。
-   差が5%を超えた場合は原因を調べる。主な原因は、モデル定義の未登録・単価の誤り、トレースの欠損、Langfuseを通らない呼び出しである。
-   DBのローカル推定費用とLangfuseの費用も、検査単位で比較できるようにする。

### 16.10 分析の切り口

Langfuse上で、少なくとも次の集計ができるようにする。

| 集計 | 使う属性 | 目的 |
|---|---|---|
| 検査1件あたりの費用 | trace | 1資料のレビュー単価の把握 |
| 検索方式別の費用 | tag `mode:*` | A〜Dの比較（POC007） |
| 記憶あり／なしの費用 | tag `memory:*` | 記憶の費用対効果（POC013） |
| チェーン別の費用 | metadata `chain` | 費用の大きい処理の特定 |
| 検査項目別の費用 | metadata `item_code` | 費用の大きい項目の特定 |
| 再試行による追加費用 | metadata `attempt` | レート制限・エラーの影響 |
| 案件別・担当者別の費用 | session id / user id | 利用状況の把握 |
| キャッシュ入力の割合 | usage内訳 | プロンプト構成の改善 |
| 記憶ジョブの費用 | trace name | バックグラウンド処理の費用 |

### 16.11 計測項目

| 項目 | 内容 | 記録先 |
|---|---|---|
| embedding_input_tokens | Embedding入力トークン数 | Langfuse・DB |
| llm_input_tokens | LLM入力トークン数 | Langfuse・DB |
| llm_cached_input_tokens | キャッシュ入力トークン数 | Langfuse・DB |
| llm_output_tokens | LLM出力トークン数（推論トークンを含む） | Langfuse・DB |
| api_call_count | API呼び出し回数（再試行を含む） | Langfuse・DB |
| api_latency | API応答時間 | Langfuse |
| processing_time | 検査全体の処理時間 | Langfuse・DB |
| memory_context_tokens | 投入した記憶のトークン数 | Langfuse |
| cost | 費用（Langfuseのモデル定義で計算） | Langfuse |
| estimated_cost_usd | ローカルの推定費用 | DB |

トークン数は `AIMessage.usage_metadata` から取得する。

------------------------------------------------------------------------

## 17. テスト・評価仕様

### 17.1 テスト方針

レビュールール集に記載された不備を、正しく検出できることを重視する。正解ラベル付きのテスト文書を作成し、方式・プロンプトの変更時に同じテストを実行する。

-   検索方式A〜Dを同じデータで比較する。
-   レビュー記憶は「あり／なし」で同じテストを実行し、差を比較する。
-   単体テストではLangChainのフェイクモデル（`FakeListChatModel` 等）を使い、APIを呼ばない。

### 17.2 PoC受入・比較評価項目

| ID | 評価項目 | 確認内容 |
|---|---|---|
| POC001 | DOCX抽出 | 見出し・段落・表の抽出結果が原文と一致する |
| POC002 | 位置特定 | 指摘から元の段落・表セル・原文引用へ戻れる |
| POC003 | レビュールール集解析 | 実際のMarkdownから項目・区分・出典を安定して抽出できる |
| POC004 | 必須項目検出 | MUSTの記載漏れ・説明不足を検出できる |
| POC005 | 禁止事項検出 | 表現一致だけでなく文脈を踏まえて評価できる |
| POC006 | 横断チェック | 離れた章・表の間の数値・説明の不整合を検出できる |
| POC007 | 検索方式比較 | 直接評価、キーワード、Embedding、ハイブリッドの品質・コストを比較できる |
| POC008 | 出力検証 | 構造化出力の形式・必須属性・根拠参照を検証できる |
| POC009 | 再現性 | 同一条件で複数回実行した判定の揺れを測定できる |
| POC010 | API計測 | モデル、トークン、API呼び出し数、応答時間、費用をLangfuseとDBに記録できる |
| POC011 | 機密情報保護 | 本文やAPIキーがログ等に出力されない |
| POC012 | 依存関係 | Docker・外部DBサーバー・専用ベクトルDBなしで一連の検査を実行できる |
| POC017 | ジョブ基盤 | Web・Worker・Redisのいずれかを再起動しても、ジョブが失われず完了する |
| POC013 | 記憶の効果 | 記憶あり／なしでPrecision・Recallの差を測定できる |
| POC014 | 記憶の安全性 | 記憶によってcritical・legal項目の判定が緩和されない |
| POC015 | 費用トレース | 検査1件の費用を、検査項目・チェーン・再試行単位までLangfuseで分解できる |
| POC016 | 費用の突合 | Langfuseの集計額とOpenAIの利用額の差が5%以内に収まる |

### 17.3 検査系テストケース

| ID | テスト内容 | 期待結果 |
|---|---|---|
| TC001 | 必須項目がすべて適切に記載 | 適合 |
| TC002 | 元本割れリスクの記載を削除 | 欠落 |
| TC003 | 為替リスクの説明が不十分 | 一部不足 |
| TC004 | 手数料の数値が章間で矛盾 | 不適合 |
| TC005 | 同じリスク説明が複数箇所に存在 | 内容に応じて適合等 |
| TC006 | レビュールール集と異なる言い換えで記載 | 意味を評価して判定 |
| TC007 | 禁止表現が肯定的な文脈で使用 | 不適合 |
| TC008 | 禁止表現が否定・引用文として使用 | 文脈を評価 |
| TC009 | 商品条件の情報が不足 | 要確認 |
| TC010 | Wordに表形式でリスクを記載 | 表を含めて評価 |
| TC011 | 見出しスタイルが設定されていない | 解析注意または要確認 |
| TC012 | DOCXが破損・不正形式 | アップロード拒否 |
| TC013 | 目論見書を選択してアップロード | 目論見書に設定されたレビュールール集だけが適用される |
| TC014 | 商品説明書を選択してアップロード | 商品説明書用のレビュールール集に切り替わる |
| TC015 | 共通レビュールール集を複数資料種別に設定 | どちらの資料種別でも適用される |
| TC016 | 1資料種別に複数レビュールール集を設定 | すべての有効なレビュールール集が検査される |
| TC017 | 資料種別にレビュールール集が未設定 | 検査開始を拒否し、設定不足を表示する |
| TC018 | 検査後にレビュールール集を更新 | 過去の検査結果は検査時点の版を保持する |
| TC019 | 適用設定を変更 | 変更後に開始した検査だけ新しい設定を使う |
| TC020 | 複数レビュールール集で同一内容を指摘 | 出典を保持したまま重複候補を識別する |
| TC021 | 画像内に重要な説明がある | 未解析要素として表示し、人間確認対象とする |
| TC022 | legal項目をAIが適合と判定 | 人間確認完了まで承認済みと表示しない |

### 17.4 レビュー記憶系テストケース

| ID | テスト内容 | 期待結果 |
|---|---|---|
| TM001 | 案件の確定事項を登録して再検査 | 横断チェックで確定値との不一致を指摘する |
| TM002 | 同種の誤検知を3回不採用にする | procedural記憶の候補と改善提案が作成される |
| TM003 | 候補状態の記憶がある状態で検査 | 候補記憶は検査に使われない |
| TM004 | critical項目を緩和する記憶を承認 | 検査には使われず、改善提案に回る |
| TM005 | 案件の確定事項を更新 | 旧記憶がsupersededになり、履歴が残る |
| TM006 | 別案件の記憶が存在する状態で検査 | 他案件の記憶が混入しない |
| TM007 | 他担当者の記憶が存在する状態で検査 | 他担当者の記憶が混入しない |
| TM008 | 確認メモに命令文を含める | 命令文が判断ルールとして抽出されない |
| TM009 | 確認メモにAPIキー・個人情報を含める | 記憶として保存されない |
| TM010 | 記憶を削除 | FTS・関連テーブルからも除外される |
| TM011 | 同じ確認記録で抽出ジョブを2回実行 | 重複記憶が作られない |
| TM012 | Worker停止中にジョブ登録し再起動 | ジョブが失われず実行される |

ジョブ基盤のテストケース：

| ID | テスト内容 | 期待結果 |
|---|---|---|
| TJ001 | 検査実行中にWorkerを強制終了 | タスクが再配送され、重複した指摘・記憶を作らずに完了する |
| TJ002 | Redis停止中に検査を開始 | ジョブはfailedになり、画面にエラーを表示する |
| TJ003 | Redisを再起動 | キュー内のタスクがAOFから復元され、実行される |
| TJ004 | 一時的なAPIエラーが続く | 指数バックオフで再試行し、上限後はdeadになる |
| TJ005 | 検査中に記憶抽出タスクを投入 | memoryキューで並行に処理され、検査を待たない |
| TJ006 | Beatの定期タスク | 記憶統合・利用量集計が予定時刻に投入される |
| TM013 | Markdownを編集して取込 | 差分が履歴に記録され、DBに反映される |

### 17.5 観測系テストケース

| ID | テスト内容 | 期待結果 |
|---|---|---|
| TL001 | Langfuseのキーを未設定で起動 | Web・Workerが起動を拒否する |
| TL002 | 検査を1件実行 | 1トレースが作成され、全チェーンのGenerationが含まれる |
| TL003 | Embeddingを伴う検査を実行 | Embeddingの呼び出しが手動記録され、費用が計上される |
| TL004 | レート制限で再試行が発生 | 各試行が別Generationとして記録される |
| TL005 | `LANGFUSE_CAPTURE_CONTENT=false` で実行 | トレースに本文・引用が含まれない |
| TL006 | 実行中にLangfuseへ接続できない | 検査は完了し、DBにトークン数が残る |
| TL007 | キャッシュ入力が発生する検査を実行 | キャッシュ入力が別単価で計算される |
| TL008 | 検索方式A〜Dで同じ文書を検査 | タグで方式別の費用を比較できる |

### 17.6 評価指標

| 指標 | 意味 |
|---|---|
| Recall | 実際の不備をどれだけ検出できたか |
| Precision | 指摘のうち正しいものの割合 |
| False Negative | 見逃した不備 |
| False Positive | 誤って指摘した内容 |
| 修正案妥当性 | 修正案がレビュールール集に沿っているか |
| 根拠正確性 | 引用・対象箇所が原文と一致するか |
| 判定の揺れ | 同一条件の複数回実行での判定差 |
| 記憶による改善幅 | 記憶あり／なしのPrecision・Recallの差 |
| 記憶抽出の採用率 | 抽出候補のうち担当者が承認した割合 |

金融商品レビューでは、重大な不備の見逃し（False Negative）を特に重視する。記憶の導入でFalse Positiveが減っても、False Negativeが増えた場合は不合格とする。MUST / SHOULD / MUST NOT別、重要度別にも評価する。

### 17.7 回帰テスト

次の変更時は、正解データを用いた回帰テストを実施する。

-   レビュールール集パーサーの変更
-   チャンク分割ルールの変更
-   Embeddingモデル・LLMモデルの変更
-   プロンプトの変更
-   検索方式・順位付けの変更
-   LangChainパッケージの更新
-   記憶の抽出・ランキング・投入ルールの変更
-   Langfuse SDKの更新（トレース構造・費用計上が変わらないことをTL001〜TL008で確認）

------------------------------------------------------------------------

## 18. 開発フェーズ

v0.3で実装済みの範囲（Phase 1〜6相当）を前提に、統合版の差分を段階的に実装する。

| Phase | 内容 | 成果物 |
|---|---|---|
| 1 | 実行環境のDocker廃止 | venv手順、Dockerfile・compose.yaml削除 |
| 2 | LangChain移行・Langfuse導入 | `openai_client.py` を `app/llm` と `app/chains` に置き換え、全呼び出しをトレース |
| 3 | Celery + Redis導入 | BackgroundTasksからの移行、キュー・Beatの設定 |
| 4 | 用語・識別子の移行 | ガイドライン → レビュールール集（付録A） |
| 5 | 検索方式比較の完了 | A〜Dの比較結果、Embedding採否の決定 |
| 6 | レビュー記憶（基本） | 案件、記憶抽出、検査への投入 |
| 7 | レビュー記憶（管理・改善） | 記憶管理画面、Consolidation、改善提案、Markdown連携 |
| 8 | 精度評価 | 記憶あり／なし比較、回帰テスト |
| 9 | T430移行 | systemd、Nginx、バックアップ、認証 |

### Phase 1：Docker廃止

-   venvでの起動手順をREADMEに記載
-   パス既定値をコンテナ前提（`/app/...`）から相対パスに変更
-   `Dockerfile`・`compose.yaml` を削除

### Phase 2：LangChain移行・Langfuse導入

LangChainへの移行と同時にLangfuseを導入する。以降のすべての検証で費用を比較できるようにするためである。

-   `app/llm/models.py` で `ChatOpenAI`（Responses API）と `OpenAIEmbeddings` を生成
-   既存Langfuseに本システム用のプロジェクトとAPIキーを作成
-   `app/llm/tracing.py` でLangfuseクライアント、`CallbackHandler`、マスキングを実装
-   Embedding呼び出しの手動記録
-   Langfuseに使用モデルの単価（キャッシュ入力を含む）を登録
-   トークン内訳のキー名と単価定義の対応を実測で確認
-   起動時の必須チェックと、送信失敗時の継続動作
-   既存プロンプトを `ChatPromptTemplate` に読み込む
-   既存のJSON Schemaを Pydantic モデルに移し、`with_structured_output` を使う
-   既存の出力検証（引用照合・判定補正）は維持する
-   移行前後で同じテストデータの判定が一致することを確認する

### Phase 3：Celery + Redis導入

-   Local PC（WSL2）・T430へのRedis導入と設定（AOF・パスワード・bind）
-   `app/celery_app.py`、キュー（analysis / memory / maintenance）、Beatスケジュール
-   `jobs` テーブルと、タスクの冪等性チェック
-   検査開始を、ジョブ登録とタスク投入に変更
-   Langfuseのトレースをタスク単位で開始・flushする
-   Windowsでの `--pool=solo` 動作確認と、テスト用の同期実行モード
-   停止・再起動時の復旧

### Phase 4：用語・識別子の移行

-   テーブル・列・ルート・テンプレート・ディレクトリ名の変更
-   既存DBのデータ移行スクリプト
-   画面表示の「ガイドライン」を「レビュールール集」に変更

### Phase 5：検索方式比較の完了

-   POC007の実施
-   Embeddingを検査の標準経路にするか決定
-   記憶検索でEmbeddingを使うか決定

### Phase 6：レビュー記憶（基本）

-   `projects` と案件の確定事項入力
-   `memory_items` / `memory_sources` / `memory_items_fts`
-   人間確認の完了をトリガーとした抽出ジョブ
-   記憶検索とContext Builder
-   `used_memory_ids` の記録

**完了条件：** 人間確認・案件情報から抽出した記憶を、後続の検査で参照できる。

### Phase 7：レビュー記憶（管理・改善）

-   記憶の一覧・編集・承認・削除画面
-   `memory_versions` / `memory_relations`
-   Memory Consolidation（Celery Beatによる定期タスク）
-   レビュールール集への改善提案
-   Markdown Export / Import

**完了条件：** 担当者が記憶を管理でき、重複・古い情報が整理される。

### Phase 8：精度評価

-   記憶あり／なしの比較（POC013）
-   記憶の安全性確認（POC014）
-   プロンプト・ランキング重みの調整

### Phase 9：T430移行

-   systemdユニット・Nginx設定
-   バックアップのsystemd timer
-   認証・HTTPS
-   `LANGFUSE_ENVIRONMENT` をT430用に切り替え

------------------------------------------------------------------------

## 19. 将来拡張

| 拡張項目 | 内容 |
|---|---|
| sqlite-vec拡張 | ベクトル件数増加時の検索高速化（SQLiteのまま） |
| Presidio | 記憶抽出前のPII検知・マスキング |
| Reranking | 候補原文・記憶のLLM再評価 |
| 認証・権限管理 | 複数担当者での利用、案件のACL |
| Wordレポート出力 | 指摘事項を別ファイルに出力 |
| 文書比較 | 修正前後の差分・検査結果比較 |
| ページ番号 | Word互換レンダリングによる実ページの特定 |
| 画像・図表解析 | Vision対応モデルによる解析 |
| ローカルEmbedding | 外部送信制約やコストへの対応 |
| 横断記憶検索 | 複数案件にまたがる過去判断の提示 |

------------------------------------------------------------------------

## 20. 未確定事項・決定事項

### 20.1 確認事項

1.  レビュールール集の具体的な書式と表記揺れ
2.  資料種別とレビュールール集の適用関係・共通レビュールール集の有無
3.  レビュールール集の更新・承認方法
4.  Wordの見出しスタイルの統一状況、表・脚注・画像の扱い
5.  アップロード文書・検査結果・レビュー記憶の保存期間
6.  OpenAI APIへ送信可能な情報の範囲
7.  利用するResponses API対応モデルとプロンプトの確定
8.  Embeddingを標準経路にするか（POC007の結果）
9.  案件の単位（商品単位か、資料系列単位か）
10. 改善提案の閾値と、提案を受け取る担当者
11. LangChainパッケージのバージョン
12. 既存Langfuseの接続URL、本システム用プロジェクトの作成、T430移設の時期
13. Langfuseに登録するモデル単価と、その更新担当

### 20.2 技術選定まとめ

| 技術・機能 | 統合版での位置付け |
|---|---|
| Python / FastAPI | 採用 |
| OpenAI API | 採用（必須） |
| LangChain（`langchain-core` / `langchain-openai`） | 採用（2.3の範囲に限定） |
| SQLite | 採用（標準DB。記憶も管理） |
| python-docx | 採用 |
| Jinja2 / HTMX | 採用 |
| tiktoken | 採用 |
| Embeddings API | 比較検証で標準経路への採否を決定 |
| NumPy | Embedding検索を使う場合に採用 |
| SQLite FTS5 | 採用。利用不可ならPython検索 |
| venv + systemd | 採用（Dockerは利用しない） |
| LangGraph / LangChain Agent | 不採用 |
| Docker / Docker Compose | 不採用 |
| PostgreSQL / pgvector | 不採用 |
| 専用ベクトルDB | 不採用 |
| Celery + Redis | 採用（ジョブ基盤。Redisはブローカー専用） |
| Langfuse | 採用（必須）。openai-query-appの既存セルフホストLangfuseに接続する |
| Presidio | 必要性確認後の任意拡張 |
| 画像OCR・Vision解析 | 本文・表の検証後に別途判断 |

### 20.3 設計原則

1.  Embeddingは関連箇所の検索に使い、類似度だけで適合性を判定しない。
2.  LLMはレビュールール集の要求と原文を根拠に評価し、判断できない場合は要確認とする。
3.  Word原本は変更しない。指摘・根拠・修正案は別画面に提示し、最終判断は人間が行う。
4.  レビュールール集は複数登録でき、資料種別と多対多で関連付ける。検査時に版を固定する。
5.  AIの一次評価と人間確認を分離して保持する。法令項目をAIで確定しない。
6.  レビュー記憶は参照データであり、レビュールール集やシステム指示より優先しない。
7.  すべての記憶に出典を持たせ、明示的な判断とAIの推測を区別する。
8.  依存は最小限に保ち、追加するものはPoCで効果を測定してから決める。
9.  OpenAI APIのすべての呼び出しをLangfuseでトレースし、費用を検査項目・チェーン単位で追跡できるようにする。

------------------------------------------------------------------------

## 付録A：用語・識別子の対応表

| 旧（v0.3・現行実装） | 新（統合版） |
|---|---|
| ガイドライン | レビュールール集 |
| `guidelines`（テーブル） | `rule_sets` |
| `guideline_versions` | `rule_set_versions` |
| `guideline_items` | `rule_items` |
| `guideline_applicability` | `rule_set_applicability` |
| `analysis_guidelines` | `analysis_rule_sets` |
| `guideline_id` / `guideline_version_id` / `guideline_item_id` | `rule_set_id` / `rule_set_version_id` / `rule_item_id` |
| `guideline_name` / `guideline_version` / `guideline_file_hash` | `rule_set_name` / `rule_set_version` / `rule_set_file_hash` |
| `guidelines/`（ディレクトリ） | `rule-sets/` |
| `/guidelines` 系ルート | `/rule-sets` 系ルート |
| `routers/guidelines.py` | `routers/rule_sets.py` |
| `services/guideline_extractor.py` / `guideline_service.py` | `services/rule_extractor.py` / `rule_set_service.py` |
| `repositories/guideline_repository.py` | `repositories/rule_set_repository.py` |
| `templates/guidelines.html` / `guideline_detail.html` | `templates/rule_sets.html` / `rule_set_detail.html` |
| `partials/applied_guidelines.html` | `partials/applied_rule_sets.html` |

## 付録B：統合元からの主な変更

| 統合元の記述 | 統合版での扱い |
|---|---|
| Docker Compose / Dockerfile（v0.3） | 削除。venv + systemd に置き換え |
| LangChain不採用、OpenAI SDKの直接呼び出し（v0.3） | `langchain-core` / `langchain-openai` に限定して採用 |
| BackgroundTasks（v0.3実装） | Celery + Redisに置き換え。ジョブの状態はSQLiteで管理 |
| Redis・Celery不採用（v0.3） | 採用に変更 |
| 第20章・第21章の改訂章（v0.3） | 本文に統合 |
| PostgreSQL 17 + pgvector + pg_trgm（memory設計） | SQLite + FTS5（trigram）。Embeddingは比較結果に従う |
| SQLAlchemy + Alembic（memory設計） | 標準ライブラリ `sqlite3`（v0.3実装に合わせる） |
| UUID / TIMESTAMPTZ / JSONB（memory設計） | TEXT（UUID文字列 / ISO 8601 / JSON） |
| Row Level Security（memory設計） | Repository層での担当者条件の強制 |
| 永続ジョブキュー（memory設計） | Celery + Redis（AOF永続化） |
| React + shadcn/ui（memory設計） | Jinja2 + HTMXに統一 |
| Langfuse v4 別Composeプロジェクト（memory設計） | 必須。openai-query-appの既存Langfuseに専用プロジェクトを作って接続する。本システムはサーバーを運用しない |
| Langfuseは任意・後続導入（v0.3） | 必須に変更。API利用料を検査項目・チェーン単位でトレースする |
| Presidioによる検査（memory設計） | 初期は正規表現による秘密情報除外。Presidioは任意拡張 |
| 会話（conversations / messages）を記憶の原データとする（memory設計） | 指摘の人間確認・案件入力を原データとする |
| 汎用チャットAppの記憶 | レビュー作業の記憶に特化 |
