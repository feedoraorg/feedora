// Generated from the backend's OpenAPI document by `npm run api-types`.
// Do not edit: CI fails when this file is stale.

export type Account = {
	username: string;
};

export type AccountChange = {
	username: string;
	current_password: string;
};

export type AiOutputs = {
	summaries: number;
	translations: number;
	chats: number;
};

export type AiUsage = {
	months: MonthUsage[];
};

export type AppliedChanges = {
	states: (ItemState | null)[];
};

export type ArticleSummary = {
	tldr: string;
	points: string[];
	lang: string;
	model: string;
	created_at: string;
	other_language: boolean;
	detail: "short" | "medium" | "long";
	other_detail: boolean;
	text_changed: boolean;
	shortened: boolean;
	tokens?: number | null;
	cost?: number | null;
};

export type ArticleTranslation = {
	lang: string;
	title: string;
	text: string;
	model: string;
	created_at: string;
	text_changed: boolean;
};

export type AudioError = {
	code: string;
	detail: string;
	said?: string | null;
};

export type AudioEstimate = {
	seconds: number;
	cost: number | null;
};

export type AudioRemoval = {
	files: number;
};

export type AutoSummaries = {
	paused: AutoSummaryPause | null;
	limited_until: string | null;
	sources: number;
	written: number;
	skipped: { [key: string]: number };
};

export type AutoSummaryPause = {
	code: string;
	detail: string;
};

export type Availability = "absent" | "ready" | "unreachable" | "signing_in";

export type CallError = {
	code: string;
	detail: string;
	said?: string | null;
};

export type Category = {
	id: number;
	name: string;
};

export type CategoryChange = {
	name: string;
};

export type Chat = {
	messages: ChatMessage[];
	text_changed: boolean;
};

export type ChatMessage = {
	role: "user" | "assistant";
	content: string;
	status: "done" | "stopped";
	model?: string | null;
	cost?: number | null;
	created_at: string;
	trimmed?: boolean;
	request_tokens?: number | null;
	lang?: string | null;
};

export type ChatRequest = {
	action: "ask" | "regenerate" | "edit";
	question?: string | null;
	replaces?: Turn | null;
	confirmed?: boolean;
};

export type Confirm = {
	tokens: number;
	cost: number | null;
};

export type Copied = {
	text: string;
};

export type Counts = {
	stream: number;
	today: number;
	sources: SourceCount[];
	saved: SourceCount[];
	topics: SourceCount[];
	categories: SourceCount[];
	trends: SourceCount[];
};

export type DatabaseSize = {
	size: number;
	unused: number;
	free: number | null;
};

export type DeletePreview = {
	articles: number;
	starred: number;
	highlights: number;
	searches: string[];
	feeds: number;
};

export type DeviceTranslation = {
	text_hash: string | null;
	title: string;
	runs: (string | null)[];
};

export type Digest = {
	id: number;
	scope: DigestScope;
	lang: string;
	model: string;
	created_at: string;
	articles: number;
	unread: number;
	audio_seconds: number | null;
	text: string;
	items: number[];
	themes: DigestTheme[];
	deep: boolean;
	stories: ItemRow[];
	episodes: Episode[];
};

export type DigestRequest = {
	view?: "stream" | "today" | "picked" | "source" | "topic" | "saved" | "category";
	id?: number | null;
	confirmed?: boolean;
	job?: string;
};

export type DigestRow = {
	id: number;
	scope: DigestScope;
	lang: string;
	model: string;
	created_at: string;
	articles: number;
	unread: number;
	audio_seconds: number | null;
};

export type DigestScope = {
	view: "stream" | "today" | "picked" | "source" | "topic" | "saved" | "category";
	id: number | null;
	name: string;
};

export type DigestTheme = {
	number: number;
	name: string;
	items: number[];
};

export type DiscussionSummary = {
	text: string;
	lang: string;
	model: string;
	created_at: string;
	other_language: boolean;
	detail: "short" | "medium" | "long";
	other_detail: boolean;
	shortened: boolean;
	tokens?: number | null;
	cost?: number | null;
};

export type Domains = {
	domains: string[];
};

export type Draft = {
	name: string;
	description?: string;
	keywords?: string;
	topic_id?: number | null;
	include?: number[];
};

export type EmbeddingModel = {
	name: string;
	folder: string | null;
	license: string | null;
	vectors: number;
};

export type Episode = {
	number: number;
	kind: "whole" | "overview" | "theme" | "other";
	theme: number | null;
	status: "queued" | "making" | "ready" | "failed" | "cancelled" | null;
	progress: number | null;
	error: AudioError | null;
	script: string | null;
	file: boolean;
	seconds: number | null;
	created_at: string | null;
};

export type Estimate = {
	articles: number;
	stories: number;
	headlines: number;
	left_out: number;
	tokens: number;
	cost: number | null;
	asks: boolean;
};

export type Example = {
	item_id: number;
	belongs: boolean;
};

export type FeedChoice = {
	url: string;
	title: string | null;
};

export type FeedList = {
	view: "starred" | "topic" | "saved" | "source" | "category";
	id?: number | null;
};

export type Found = {
	url: string;
	as_browser: boolean;
	via_browser?: boolean;
	feeds: ProposedFeed[];
	other: string[];
	tokens: number;
	cost: number | null;
	model: string;
	prompt_hash: string;
};

export type HackerNews = {
	author: string | null;
	posted_at: string | null;
	text: "post" | "page" | "both" | null;
	link: "not_loaded" | "unreadable" | null;
};

export type HiddenItem = {
	id: number;
	title: string;
	url: string;
	sources: RowSource[];
	hidden_at: string;
	rule_id: number | null;
};

export type HiddenPage = {
	items: HiddenItem[];
	next_cursor: string | null;
	total: number;
};

export type Highlight = {
	id: number;
	item_id: number;
	quote: string;
	prefix: string;
	suffix: string;
	start: number;
	note: string | null;
	created_at: string;
};

export type HighlightPage = {
	highlights: HighlightRow[];
	next_cursor: string | null;
};

export type HighlightRow = {
	id: number;
	item_id: number;
	quote: string;
	prefix: string;
	suffix: string;
	start: number;
	note: string | null;
	created_at: string;
	title: string;
	source: string | null;
	lang?: string | null;
};

export type ImportFailure = {
	url: string;
	code: string;
	detail: string;
	site: string | null;
};

export type ImportSummary = {
	added: Source[];
	skipped: number;
	failed: ImportFailure[];
};

export type Item = {
	id: number;
	title: string;
	url: string;
	author: string | null;
	published_at: string | null;
	first_seen_at: string;
	listed_at: string;
	sources: ItemSource[];
	text: string | null;
	content_from: "page" | "feed" | "fallback" | "none" | "pdf" | null;
	text_removed: boolean;
	page_blocked: "paywall" | "challenge" | "region" | null;
	has_feed_text: boolean;
	own_text: boolean;
	hacker_news?: HackerNews | null;
	lang: string | null;
	media: ItemMedia | null;
	expected_seconds: number;
	read: boolean;
	starred: boolean;
	picked: boolean;
	feedback: -1 | 1 | null;
	summary: ArticleSummary | null;
	has_discussion: boolean;
	discussion_summary: DiscussionSummary | null;
	translations: ArticleTranslation[];
	story: StoryMember[];
	topics: ItemTopic[];
	highlights: Highlight[];
};

export type ItemMedia = {
	url: string;
	type: string;
	seconds: number | null;
};

export type ItemPage = {
	items: ItemRow[];
	next_cursor: string | null;
	newest: string | null;
	reranked?: boolean;
	definition?: string | null;
};

export type ItemRow = {
	id: number;
	title: string;
	url: string;
	sources: RowSource[];
	published_at: string | null;
	first_seen_at: string;
	listed_at: string;
	read: boolean;
	starred: boolean;
	picked: boolean;
	label: "title_only" | "pdf" | null;
	story_others: number;
	picture: string | null;
	lang?: string | null;
};

export type ItemSource = {
	id: number;
	title: string;
	comments_url: string | null;
	comments_site: string | null;
	sender?: string | null;
};

export type ItemState = {
	read: boolean;
	starred: boolean;
	picked: boolean;
	picked_at?: string | null;
	feedback: -1 | 1 | null;
	story_changed?: number[];
};

export type ItemTopic = {
	id: number;
	name: string;
	by_user: boolean;
};

export type JobProgress = {
	name: string;
	backlog: number;
	failing: boolean;
};

export type KnownSource = {
	id: number;
	title: string;
};

export type LastCall = {
	tokens: number;
	cost: number | null;
	at: string;
};

export type Latest = {
	proposal: Proposal | null;
	sent_to: SentTo | null;
};

export type LeftStory = {
	read: boolean;
};

export type ListFeed = {
	id: number;
	view: "starred" | "topic" | "saved" | "source" | "category";
	list_id: number | null;
	name: string | null;
	url: string;
};

export type ListOrder = "newest" | "oldest" | "top";

export type Login = {
	username: string;
	password: string;
};

export type Loop = {
	name: string;
	last_run: string | null;
	last_error: LoopError | null;
	failing: boolean;
	backlog: number;
};

export type LoopError = {
	at: string;
	error: string;
	detail: string | null;
};

export type MarkRead = {
	view: View;
	id?: number | null;
	up_to: string;
	definition?: string | null;
};

export type MarkUnread = {
	ids: number[];
	read_at: string;
};

export type MarkedItems = {
	ids: number[];
};

export type MarkedRead = {
	ids: number[];
	read_at: string;
};

export type MaxAge = {
	days: number;
};

export type Model = {
	id: string;
	context_length: number | null;
	price_in: number | null;
	price_out: number | null;
	outputs?: string[] | null;
	voices?: string[];
	reasoning?: boolean;
};

export type ModelSetting = {
	provider_id: number | null;
	model: string | null;
	max_input_tokens: number;
	price_in: number | null;
	price_out: number | null;
	extra_instructions: string;
	extra_json: { [key: string]: unknown } | null;
	voice: string | null;
	routing: "balanced" | "nitro" | "floor";
};

export type ModelSettingChange = {
	provider_id?: number | null;
	model?: string | null;
	max_input_tokens?: number | null;
	price_in?: number | null;
	price_out?: number | null;
	extra_instructions?: string;
	extra_json?: { [key: string]: unknown } | null;
	voice?: string | null;
	routing?: "balanced" | "nitro" | "floor";
};

export type ModelSettings = {
	text: ModelSetting;
	chat: ModelSetting;
	speech: ModelSetting;
	discovery: ModelSetting;
	preview_characters: number;
};

export type ModelUsage = {
	kind: "text" | "chat" | "speech" | "discovery";
	calls: number;
	tokens_in: number;
	tokens_out: number;
	cost: number | null;
	uncosted_calls: number;
};

export type Models = {
	fetched_at: string | null;
	models: Model[];
};

export type MonthUsage = {
	month: string;
	models: ModelUsage[];
};

export type Neighbor = {
	id: number;
	title: string;
};

export type Neighbors = {
	previous: Neighbor | null;
	next: Neighbor | null;
};

export type NewHighlight = {
	quote: string;
	prefix?: string;
	suffix?: string;
	start: number;
	note?: string | null;
	merges?: number[];
};

export type NewProvider = {
	name: string;
	base_url: string;
	api_key?: string | null;
};

export type NewRule = {
	kind: "max_age" | "title_pattern" | "domain";
	params: MaxAge | TitlePattern | Domains;
	scope?: Scope;
	enabled?: boolean;
};

export type NewSavedSearch = {
	name: string;
	query: string;
	source_id?: number | null;
};

export type NewTopic = {
	name: string;
	description?: string;
	keywords?: string;
	examples?: Example[];
	suggestion_id?: number | null;
};

export type NoteChange = {
	note: string | null;
	was: string | null;
};

export type OfflineArticles = {
	items: Item[];
};

export type OfflineChange = {
	id: string;
	item_id: number;
	first_seen_at: string;
	seconds_ago: number;
	state?: StateChange | null;
	reading_seconds?: number | null;
};

export type OfflineChanges = {
	changes: OfflineChange[];
};

export type OfflineList = {
	items: OfflineRow[];
	newest: string | null;
};

export type OfflineRow = {
	id: number;
	title: string;
	url: string;
	sources: RowSource[];
	published_at: string | null;
	first_seen_at: string;
	listed_at: string;
	read: boolean;
	starred: boolean;
	picked: boolean;
	label: "title_only" | "pdf" | null;
	story_others: number;
	picture: string | null;
	lang?: string | null;
	story: number | null;
	score: number | null;
	topics: number[];
	feedback: -1 | 1 | null;
	starred_at: string | null;
	picked_at: string | null;
	version: string;
};

export type OpenSignIn = {
	sign_in: SigningIn | null;
};

export type OpmlFile = {
	opml: string;
};

export type Order = "relevance" | "latest";

export type OutputLanguage = {
	tag: string;
	name: string;
};

export type PageRules = {
	model: string;
	written_at: string;
	changed_since: string | null;
	finds_fewer: boolean;
	via_browser: boolean;
	signed_out_since: string | null;
};

export type PasswordChange = {
	current_password: string;
	new_password: string;
};

export type Pasted = {
	url: string;
};

export type Pick = {
	id: number;
	picked_at: string;
};

export type PickingChange = {
	id: number;
	picked: boolean;
	left_at?: string | null;
	picked_at: string | null;
};

export type PickingUndo = {
	changes: PickingChange[];
};

export type Picks = {
	picks: Pick[];
};

export type Preview = {
	source: SourcePreview | null;
	feeds: FeedChoice[];
};

export type PreviewRow = {
	id: number;
	title: string;
	published_at: string | null;
	first_seen_at: string;
	listed_at: string;
	sources: StorySource[];
	tagged: boolean;
};

export type PromptVersion = {
	task: string;
	hash: string;
};

export type Proposal = {
	id: number;
	url: string;
	source_id: number | null;
	via_browser: boolean;
	status: "running" | "confirm" | "ready" | "failed";
	step: "fetching" | "waiting" | "analyzing" | null;
	confirm: Confirm | null;
	result: Found | null;
	error: CallError | null;
	created_at: string;
};

export type ProposedFeed = {
	id: string;
	name: string;
	pattern: string;
	rules: { [key: string]: string };
	source?: KnownSource | null;
	same_as?: number[];
	count: number;
	untitled?: number;
	fields: ("date" | "author" | "summary" | "comments")[];
	has_next: boolean;
	headlines: feedora__sources__analysis__Headline[];
	samples: Sample[];
};

export type Provider = {
	id: number;
	name: string;
	base_url: string;
	key_last4: string | null;
	needs_key: boolean;
	used_by: ("text" | "chat" | "speech" | "discovery")[];
};

export type ProviderChange = {
	name?: string | null;
	base_url?: string | null;
	api_key?: string | null;
};

export type RankingSignals = {
	feedback: number;
	reading: number;
	ai_actions: number;
};

export type ReadingTime = {
	seconds: number;
};

export type Reason = {
	kind: "topic" | "source" | "title_only" | "content" | "liked" | "disliked";
	raises: boolean;
	topic?: TopicRef | null;
	source?: RowSource | null;
	articles?: Neighbor[];
};

export type RecentProblem = {
	time: string;
	level: string;
	module: string;
	message: string;
	fields: { [key: string]: string };
	error: string | null;
};

export type Removal = {
	was: string | null;
};

export type Reset = {
	password: string;
};

export type RowSource = {
	id: number;
	title: string;
	sender?: string | null;
};

export type Rule = {
	id: number;
	kind: "max_age" | "title_pattern" | "domain";
	params: MaxAge | TitlePattern | Domains;
	scope: Scope;
	enabled: boolean;
	hidden: number;
};

export type RuleChange = {
	params?: MaxAge | TitlePattern | Domains | null;
	scope?: Scope | null;
	enabled?: boolean | null;
};

export type RunOut = {
	text: string;
	translated: boolean;
};

export type Sample = {
	title: string;
	url: string;
	content: "page" | "none" | "paywall";
	length: number | null;
};

export type SavedPage = {
	item_id: number;
	known: boolean;
	source: Source;
};

export type SavedSearch = {
	id: number;
	name: string;
	query: string;
	source_id: number | null;
};

export type SavedSearchChange = {
	name?: string | null;
	query?: string | null;
	source_id?: number | null;
};

export type SavedTopic = {
	topic: Topic;
	similar_to: TopicRef | null;
};

export type Scope = {
	kinds: ("rss" | "hn" | "youtube" | "x" | "facebook" | "mail" | "web")[];
	sources: number[];
};

export type SearchPage = {
	items: SearchRow[];
	next_cursor: string | null;
};

export type SearchRow = {
	id: number;
	title: string;
	url: string;
	sources: RowSource[];
	published_at: string | null;
	first_seen_at: string;
	listed_at: string;
	read: boolean;
	starred: boolean;
	picked: boolean;
	label: "title_only" | "pdf" | null;
	story_others: number;
	picture: string | null;
	lang?: string | null;
	snippet: Segment[];
};

export type Segment = {
	text: string;
	match: boolean;
};

export type SentTo = {
	provider: string;
	model: string;
};

export type Settings = {
	fetch_interval_minutes: 15 | 30 | 60 | 120 | 360 | 720;
	keep_text_days: 0 | 182 | 365 | 730;
	audio_keep_days: 0 | 7 | 30 | 91 | 365;
	ai_output_language: "interface" | OutputLanguage;
	summary_detail: "short" | "medium" | "long";
	automatic_summaries_per_day: 0 | 5 | 10 | 25 | 50 | 100;
	time_zone: string | null;
	use_reading_activity: boolean;
	interface_language: "auto" | "ar" | "cs" | "de" | "en" | "es" | "fr" | "hi" | "id" | "it" | "ja" | "ko" | "nl" | "pl" | "pt" | "ru" | "sv" | "tr" | "vi" | "zh-Hans" | "zh-Hant";
	region: "auto" | string;
	hour_cycle: "auto" | "h12" | "h23";
	automatic_language: "ar" | "cs" | "de" | "en" | "es" | "fr" | "hi" | "id" | "it" | "ja" | "ko" | "nl" | "pl" | "pt" | "ru" | "sv" | "tr" | "vi" | "zh-Hans" | "zh-Hant" | null;
	topic_suggestions_auto: boolean;
	article_pictures: boolean;
	devices_reset_at: string | null;
};

export type SettingsChange = {
	fetch_interval_minutes?: 15 | 30 | 60 | 120 | 360 | 720 | null;
	keep_text_days?: 0 | 182 | 365 | 730 | null;
	audio_keep_days?: 0 | 7 | 30 | 91 | 365 | null;
	ai_output_language?: "interface" | OutputLanguage | null;
	summary_detail?: "short" | "medium" | "long" | null;
	automatic_summaries_per_day?: 0 | 5 | 10 | 25 | 50 | 100 | null;
	time_zone?: string | null;
	use_reading_activity?: boolean | null;
	interface_language?: "auto" | "ar" | "cs" | "de" | "en" | "es" | "fr" | "hi" | "id" | "it" | "ja" | "ko" | "nl" | "pl" | "pt" | "ru" | "sv" | "tr" | "vi" | "zh-Hans" | "zh-Hant" | null;
	region?: "auto" | string | null;
	hour_cycle?: "auto" | "h12" | "h23" | null;
	automatic_language?: "ar" | "cs" | "de" | "en" | "es" | "fr" | "hi" | "id" | "it" | "ja" | "ko" | "nl" | "pl" | "pt" | "ru" | "sv" | "tr" | "vi" | "zh-Hans" | "zh-Hant" | null;
	topic_suggestions_auto?: boolean | null;
	article_pictures?: boolean | null;
};

export type Setup = {
	code: string;
	username: string;
	password: string;
	time_zone?: string | null;
};

export type SigningIn = {
	url: string;
	expires_at: string;
};

export type Similar = {
	items: ItemRow[];
};

export type Source = {
	id: number;
	kind: "rss" | "hn" | "youtube" | "x" | "facebook" | "mail" | "web" | "pages";
	url: string;
	title: string;
	feed_title: string;
	custom_title: string | null;
	text_from: "page" | "feed";
	status: "active" | "paused" | "gone";
	unread: number;
	error_since: string | null;
	last_error: string | null;
	last_new_at: string | null;
	fetched: boolean;
	icon_url: string | null;
	rules: PageRules | null;
	text_choice: boolean;
	category_id: number | null;
	in_stream: boolean;
	auto_summaries: boolean;
	turned_off: boolean;
	login_refused: boolean;
};

export type SourceChange = {
	custom_title?: string | null;
	text_from?: "page" | "feed" | null;
	paused?: boolean | null;
	url?: string | null;
	category?: string | null;
	in_stream?: boolean | null;
	auto_summaries?: boolean | null;
};

export type SourceCount = {
	id: number;
	count: number;
};

export type SourceFetches = {
	id: number;
	last_fetch_at: string | null;
	articles: number;
	as_browser: boolean;
};

export type SourcePreview = {
	kind: "rss" | "hn" | "youtube" | "x" | "facebook" | "mail" | "web";
	url: string;
	title: string;
	icon_url: string | null;
	default_icon: string;
	headlines: feedora__sources__routes__Headline[];
};

export type SourceStats = {
	id: number;
	arrived: number;
	hidden: number;
	opened: number;
	read_seconds: number;
	liked: number;
	disliked: number;
	starred: number;
};

export type StateChange = {
	read?: boolean | null;
	read_via?: "open" | "manual" | "bulk";
	starred?: boolean | null;
	picked?: boolean | null;
	feedback?: -1 | 1 | null;
};

export type Status = {
	version: string;
	time_zone: string;
	time_zone_from_env: boolean;
	unread: Counts;
	starred: number;
	picked: number;
	highlights: number;
	unread_digests: number;
	trending: number;
	newest: string | null;
	new: Counts | null;
	new_unread: number | null;
	jobs: JobProgress[];
	secret_changed_at: string | null;
	embedding_model_changed: boolean;
	low_disk_free: number | null;
	topic_suggestions: number | null;
	browser: Availability;
	writing_digest: WritingDigest | null;
};

export type Story = {
	members: StoryMember[];
};

export type StoryMember = {
	id: number;
	title: string;
	first_seen_at: string;
	read: boolean;
	sources: StorySource[];
};

export type StorySource = {
	id: number;
	title: string;
};

export type SuggestCall = {
	running: boolean;
	found: number | null;
	error: CallError | null;
};

export type SuggestionExample = {
	item_id: number;
	title: string;
	belongs: boolean;
};

export type SupportedSiteRow = {
	id: "feeds" | "web" | "youtube" | "hn" | "google_news" | "github" | "known_feeds" | "other" | "signed_in" | "mail";
	name: string;
	group: "any" | "direct" | "best_effort" | "browser" | "mailbox";
	kind: "rss" | "hn" | "youtube" | "x" | "facebook" | "mail" | "web";
	example: string;
	docs: string;
	turned_off: boolean;
};

export type SystemOverview = {
	sources: SourceFetches[];
	loops: Loop[];
	problems: RecentProblem[];
	prompts: PromptVersion[];
	embedding_model: EmbeddingModel;
	auto_summaries: AutoSummaries;
	topic_suggestions: TopicSuggestionsJob;
	started_at: string;
};

export type TestResult = {
	models: number;
};

export type TextRemoval = {
	articles: number;
	summaries: number;
	translations: number;
	chats: number;
};

export type TitlePattern = {
	terms: string[];
};

export type ToAdd = {
	feed: string;
	name?: string;
};

export type ToDiscover = {
	url?: string;
	proposal_id?: number | null;
	source_id?: number | null;
	confirmed?: boolean;
	via_browser?: boolean;
};

export type ToPreview = {
	url: string;
	source_id?: number | null;
};

export type ToSave = {
	url: string;
};

export type ToSignIn = {
	url: string;
};

export type ToType = {
	text: string;
};

export type Topic = {
	id: number;
	name: string;
	description: string;
	keywords: string;
};

export type TopicChange = {
	name?: string | null;
	description?: string | null;
	keywords?: string | null;
	examples?: Example[] | null;
};

export type TopicChoice = {
	topic_id: number;
	belongs: boolean;
};

export type TopicPreview = {
	rows: PreviewRow[];
	tagged: number;
	threshold: number;
};

export type TopicRef = {
	id: number;
	name: string;
};

export type TopicSuggestion = {
	id: number;
	name: string;
	description: string;
	keywords: string;
	examples: SuggestionExample[];
	tagged: number | null;
	similar_to: TopicRef | null;
	automatic: boolean;
	created_at: string;
};

export type TopicSuggestions = {
	suggestions: TopicSuggestion[];
	uncovered: number;
	last_call: LastCall | null;
	call: SuggestCall;
};

export type TopicSuggestionsJob = {
	paused: AutoSummaryPause | null;
};

export type TranslationRuns = {
	title: string;
	text_hash: string | null;
	runs: RunOut[];
};

export type Trend = {
	id: number;
	name: string;
	ended: boolean;
};

export type TrendRow = {
	id: number;
	name: string;
	articles: number;
	sources: number;
	first_listed_at: string | null;
	new: boolean;
	unread: boolean;
};

export type Trends = {
	ready: boolean;
	trends: TrendRow[];
};

export type Turn = {
	index: number;
	question: string;
};

export type View = "stream" | "today" | "source" | "starred" | "picked" | "saved" | "topic" | "category" | "trend";

export type Why = {
	trained: boolean;
	reasons: Reason[];
};

export type WritingDigest = {
	view: "stream" | "today" | "picked" | "source" | "topic" | "saved" | "category";
	id: number | null;
	job: string;
};

export type feedora__ai__summaries__Asked = {
	confirmed?: boolean;
};

export type feedora__ai__translations__Asked = {
	language?: OutputLanguage | null;
	confirmed?: boolean;
	device?: DeviceTranslation | null;
};

export type feedora__sources__analysis__Headline = {
	title: string;
	url: string;
	published_at: string | null;
};

export type feedora__sources__routes__Headline = {
	title: string;
	url: string;
	published_at: string | null;
};

export interface paths {
	"/api/auth/setup": {
		post: {
			path: never;
			query: never;
			body: Setup;
			response: null;
		};
	};
	"/api/auth/login": {
		post: {
			path: never;
			query: never;
			body: Login;
			response: null;
		};
	};
	"/api/auth/logout": {
		post: {
			path: never;
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/auth/logout-all": {
		post: {
			path: never;
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/account": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Account;
		};
		patch: {
			path: never;
			query: never;
			body: AccountChange;
			response: Account;
		};
	};
	"/api/account/password": {
		post: {
			path: never;
			query: never;
			body: PasswordChange;
			response: null;
		};
	};
	"/api/status": {
		get: {
			path: never;
			query: {
				since?: string | null;
				view?: View | null;
				id?: number | null;
			};
			body: never;
			response: Status;
		};
	};
	"/api/database": {
		get: {
			path: never;
			query: never;
			body: never;
			response: DatabaseSize;
		};
	};
	"/api/database/compact": {
		post: {
			path: never;
			query: never;
			body: never;
			response: DatabaseSize;
		};
	};
	"/api/database/download": {
		get: {
			path: never;
			query: never;
			body: never;
			response: unknown;
		};
	};
	"/api/system": {
		get: {
			path: never;
			query: never;
			body: never;
			response: SystemOverview;
		};
	};
	"/api/system/auto-summaries/resume": {
		post: {
			path: never;
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/reset": {
		post: {
			path: never;
			query: never;
			body: Reset;
			response: null;
		};
	};
	"/api/items": {
		get: {
			path: never;
			query: {
				view?: View;
				id?: number | null;
				unread?: boolean;
				order?: ListOrder;
				cursor?: string | null;
			};
			body: never;
			response: ItemPage;
		};
	};
	"/api/items/{item_id}/neighbors": {
		get: {
			path: {
				item_id: number;
			};
			query: {
				view?: View;
				id?: number | null;
				unread?: boolean;
				order?: ListOrder;
			};
			body: never;
			response: Neighbors;
		};
	};
	"/api/items/{item_id}": {
		get: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: Item;
		};
	};
	"/api/items/{item_id}/picture": {
		get: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: unknown;
		};
	};
	"/api/items/{item_id}/state": {
		put: {
			path: {
				item_id: number;
			};
			query: never;
			body: StateChange;
			response: ItemState;
		};
	};
	"/api/items/mark-read": {
		post: {
			path: never;
			query: never;
			body: MarkRead;
			response: MarkedRead;
		};
	};
	"/api/items/mark-unread": {
		post: {
			path: never;
			query: never;
			body: MarkUnread;
			response: MarkedItems;
		};
	};
	"/api/items/clear-picks": {
		post: {
			path: never;
			query: never;
			body: never;
			response: Picks;
		};
	};
	"/api/picks": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Picks;
		};
	};
	"/api/picks/undo": {
		post: {
			path: never;
			query: never;
			body: PickingUndo;
			response: MarkedItems;
		};
	};
	"/api/items/restore-picks": {
		post: {
			path: never;
			query: never;
			body: Picks;
			response: MarkedItems;
		};
	};
	"/api/items/{item_id}/reading-time": {
		post: {
			path: {
				item_id: number;
			};
			query: never;
			body: ReadingTime;
			response: null;
		};
	};
	"/api/offline": {
		get: {
			path: never;
			query: never;
			body: never;
			response: OfflineList;
		};
	};
	"/api/offline/articles": {
		get: {
			path: never;
			query: {
				ids: string;
			};
			body: never;
			response: OfflineArticles;
		};
	};
	"/api/offline/changes": {
		post: {
			path: never;
			query: never;
			body: OfflineChanges;
			response: AppliedChanges;
		};
	};
	"/api/items/{item_id}/highlights": {
		post: {
			path: {
				item_id: number;
			};
			query: never;
			body: NewHighlight;
			response: Highlight;
		};
	};
	"/api/highlights/{highlight_id}": {
		delete: {
			path: {
				highlight_id: number;
			};
			query: never;
			body: Removal;
			response: null;
		};
		patch: {
			path: {
				highlight_id: number;
			};
			query: never;
			body: NoteChange;
			response: Highlight;
		};
	};
	"/api/highlights": {
		get: {
			path: never;
			query: {
				q?: string;
				cursor?: string | null;
			};
			body: never;
			response: HighlightPage;
		};
	};
	"/api/items/{item_id}/story": {
		get: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: Story;
		};
	};
	"/api/items/{item_id}/not-same-story": {
		post: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: LeftStory;
		};
	};
	"/api/items/{item_id}/refetch": {
		post: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: Item;
		};
	};
	"/api/items/{item_id}/use-feed-text": {
		post: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: Item;
		};
	};
	"/api/settings/text-removal": {
		get: {
			path: never;
			query: {
				days: 0 | 182 | 365 | 730;
			};
			body: never;
			response: TextRemoval;
		};
	};
	"/api/search": {
		get: {
			path: never;
			query: {
				q: string;
				order?: Order;
				source?: number | null;
				topic?: number | null;
				starred?: boolean;
				since?: string | null;
				until?: string | null;
				cursor?: string | null;
			};
			body: never;
			response: SearchPage;
		};
	};
	"/api/saved-searches": {
		get: {
			path: never;
			query: never;
			body: never;
			response: SavedSearch[];
		};
		post: {
			path: never;
			query: never;
			body: NewSavedSearch;
			response: SavedSearch;
		};
	};
	"/api/saved-searches/{saved_search_id}": {
		delete: {
			path: {
				saved_search_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
		patch: {
			path: {
				saved_search_id: number;
			};
			query: never;
			body: SavedSearchChange;
			response: SavedSearch;
		};
	};
	"/api/list-feeds": {
		get: {
			path: never;
			query: never;
			body: never;
			response: ListFeed[];
		};
		post: {
			path: never;
			query: never;
			body: FeedList;
			response: ListFeed;
		};
	};
	"/api/list-feeds/{list_feed_id}/address": {
		post: {
			path: {
				list_feed_id: number;
			};
			query: never;
			body: never;
			response: ListFeed;
		};
	};
	"/api/list-feeds/{list_feed_id}": {
		delete: {
			path: {
				list_feed_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/items/{item_id}/topics": {
		put: {
			path: {
				item_id: number;
			};
			query: never;
			body: TopicChoice;
			response: ItemTopic[];
		};
	};
	"/api/topics/preview": {
		post: {
			path: never;
			query: never;
			body: Draft;
			response: TopicPreview;
		};
	};
	"/api/topics/suggestions": {
		get: {
			path: never;
			query: never;
			body: never;
			response: TopicSuggestions;
		};
		post: {
			path: never;
			query: never;
			body: never;
			response: SuggestCall;
		};
	};
	"/api/topics/suggestions/{suggestion_id}": {
		delete: {
			path: {
				suggestion_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/sources/discover": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Latest;
		};
		post: {
			path: never;
			query: never;
			body: ToDiscover;
			response: Proposal;
		};
	};
	"/api/sources/discover/{proposal_id}/add": {
		post: {
			path: {
				proposal_id: number;
			};
			query: never;
			body: ToAdd;
			response: Source;
		};
	};
	"/api/sources/discover/{proposal_id}": {
		delete: {
			path: {
				proposal_id: number;
			};
			query: {
				feed?: string | null;
			};
			body: never;
			response: null;
		};
	};
	"/api/browser/sign-in": {
		get: {
			path: never;
			query: never;
			body: never;
			response: OpenSignIn;
		};
		post: {
			path: never;
			query: never;
			body: ToSignIn;
			response: SigningIn;
		};
	};
	"/api/browser/sign-in/done": {
		post: {
			path: never;
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/browser/sign-in/type": {
		post: {
			path: never;
			query: never;
			body: ToType;
			response: null;
		};
	};
	"/api/browser/sign-in/copied": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Copied;
		};
	};
	"/api/browser/sign-out-all": {
		post: {
			path: never;
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/topics": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Topic[];
		};
		post: {
			path: never;
			query: never;
			body: NewTopic;
			response: SavedTopic;
		};
	};
	"/api/topics/{topic_id}": {
		delete: {
			path: {
				topic_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
		patch: {
			path: {
				topic_id: number;
			};
			query: never;
			body: TopicChange;
			response: SavedTopic;
		};
	};
	"/api/trends": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Trends;
		};
	};
	"/api/trends/{trend_id}": {
		get: {
			path: {
				trend_id: number;
			};
			query: never;
			body: never;
			response: Trend;
		};
	};
	"/api/sources/stats": {
		get: {
			path: never;
			query: never;
			body: never;
			response: SourceStats[];
		};
	};
	"/api/sources/supported": {
		get: {
			path: never;
			query: never;
			body: never;
			response: SupportedSiteRow[];
		};
	};
	"/api/sources/preview": {
		post: {
			path: never;
			query: never;
			body: ToPreview;
			response: Preview;
		};
	};
	"/api/sources": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Source[];
		};
		post: {
			path: never;
			query: never;
			body: Pasted;
			response: Source;
		};
	};
	"/api/sources/refresh": {
		post: {
			path: never;
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/sources/{source_id}/fetch": {
		post: {
			path: {
				source_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/sources/{source_id}": {
		delete: {
			path: {
				source_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
		patch: {
			path: {
				source_id: number;
			};
			query: never;
			body: SourceChange;
			response: Source;
		};
	};
	"/api/sources/{source_id}/delete-preview": {
		get: {
			path: {
				source_id: number;
			};
			query: never;
			body: never;
			response: DeletePreview;
		};
	};
	"/api/sources/{source_id}/icon": {
		get: {
			path: {
				source_id: number;
			};
			query: never;
			body: never;
			response: unknown;
		};
	};
	"/api/categories": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Category[];
		};
	};
	"/api/categories/{category_id}": {
		delete: {
			path: {
				category_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
		patch: {
			path: {
				category_id: number;
			};
			query: never;
			body: CategoryChange;
			response: Category;
		};
	};
	"/api/opml": {
		get: {
			path: never;
			query: never;
			body: never;
			response: unknown;
		};
		post: {
			path: never;
			query: never;
			body: OpmlFile;
			response: ImportSummary;
		};
	};
	"/api/pages": {
		post: {
			path: never;
			query: never;
			body: ToSave;
			response: SavedPage;
		};
	};
	"/api/pages/{item_id}": {
		delete: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/filters/hidden": {
		get: {
			path: never;
			query: {
				cursor?: string | null;
			};
			body: never;
			response: HiddenPage;
		};
	};
	"/api/items/{item_id}/restore": {
		post: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/filters": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Rule[];
		};
		post: {
			path: never;
			query: never;
			body: NewRule;
			response: Rule;
		};
	};
	"/api/filters/{rule_id}": {
		delete: {
			path: {
				rule_id: number;
			};
			query: {
				restore: boolean;
			};
			body: never;
			response: null;
		};
		patch: {
			path: {
				rule_id: number;
			};
			query: never;
			body: RuleChange;
			response: Rule;
		};
	};
	"/api/settings": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Settings;
		};
		patch: {
			path: never;
			query: never;
			body: SettingsChange;
			response: Settings;
		};
	};
	"/api/settings/reset": {
		post: {
			path: never;
			query: never;
			body: never;
			response: Settings;
		};
	};
	"/api/settings/reset-preferences": {
		post: {
			path: never;
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/settings/ranking-signals": {
		get: {
			path: never;
			query: never;
			body: never;
			response: RankingSignals;
		};
		delete: {
			path: never;
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/items/{item_id}/why": {
		get: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: Why;
		};
	};
	"/api/items/{item_id}/similar": {
		get: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: Similar;
		};
	};
	"/api/providers": {
		get: {
			path: never;
			query: never;
			body: never;
			response: Provider[];
		};
		post: {
			path: never;
			query: never;
			body: NewProvider;
			response: Provider;
		};
	};
	"/api/providers/{provider_id}": {
		delete: {
			path: {
				provider_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
		patch: {
			path: {
				provider_id: number;
			};
			query: never;
			body: ProviderChange;
			response: Provider;
		};
	};
	"/api/providers/{provider_id}/key": {
		delete: {
			path: {
				provider_id: number;
			};
			query: never;
			body: never;
			response: Provider;
		};
	};
	"/api/providers/{provider_id}/test": {
		post: {
			path: {
				provider_id: number;
			};
			query: never;
			body: never;
			response: TestResult;
		};
	};
	"/api/providers/{provider_id}/models": {
		get: {
			path: {
				provider_id: number;
			};
			query: never;
			body: never;
			response: Models;
		};
	};
	"/api/ai/models": {
		get: {
			path: never;
			query: never;
			body: never;
			response: ModelSettings;
		};
	};
	"/api/ai/models/{kind}": {
		put: {
			path: {
				kind: "text" | "chat" | "speech" | "discovery";
			};
			query: never;
			body: ModelSettingChange;
			response: ModelSetting;
		};
	};
	"/api/items/{item_id}/summary": {
		post: {
			path: {
				item_id: number;
			};
			query: never;
			body: feedora__ai__summaries__Asked | null;
			response: unknown;
		};
	};
	"/api/items/{item_id}/summary/size": {
		get: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: Confirm;
		};
	};
	"/api/items/{item_id}/translation/runs": {
		get: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: TranslationRuns;
		};
	};
	"/api/items/{item_id}/translation": {
		post: {
			path: {
				item_id: number;
			};
			query: never;
			body: feedora__ai__translations__Asked | null;
			response: unknown;
		};
	};
	"/api/items/{item_id}/discussion-summary": {
		post: {
			path: {
				item_id: number;
			};
			query: never;
			body: feedora__ai__summaries__Asked | null;
			response: unknown;
		};
	};
	"/api/items/{item_id}/chat": {
		get: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: Chat;
		};
		post: {
			path: {
				item_id: number;
			};
			query: never;
			body: ChatRequest;
			response: unknown;
		};
		delete: {
			path: {
				item_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/ai/usage": {
		get: {
			path: never;
			query: never;
			body: never;
			response: AiUsage;
		};
	};
	"/api/ai/speech-preview": {
		post: {
			path: never;
			query: never;
			body: never;
			response: unknown;
		};
	};
	"/api/ai/outputs": {
		get: {
			path: never;
			query: never;
			body: never;
			response: AiOutputs;
		};
		delete: {
			path: never;
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/digests/estimate": {
		get: {
			path: never;
			query: {
				view?: "stream" | "today" | "picked" | "source" | "topic" | "saved" | "category";
				id?: number | null;
			};
			body: never;
			response: Estimate;
		};
	};
	"/api/digests": {
		get: {
			path: never;
			query: never;
			body: never;
			response: DigestRow[];
		};
		post: {
			path: never;
			query: never;
			body: DigestRequest;
			response: unknown;
		};
	};
	"/api/digests/writing": {
		get: {
			path: never;
			query: {
				job?: string | null;
			};
			body: never;
			response: unknown;
		};
		delete: {
			path: never;
			query: {
				job?: string | null;
			};
			body: never;
			response: null;
		};
	};
	"/api/digests/{digest_id}": {
		get: {
			path: {
				digest_id: number;
			};
			query: never;
			body: never;
			response: Digest;
		};
		delete: {
			path: {
				digest_id: number;
			};
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/digests/{digest_id}/mark-read": {
		post: {
			path: {
				digest_id: number;
			};
			query: {
				theme?: number | null;
			};
			body: never;
			response: MarkedRead;
		};
	};
	"/api/digests/{digest_id}/episodes/{number}/audio/estimate": {
		get: {
			path: {
				digest_id: number;
				number: number;
			};
			query: never;
			body: never;
			response: AudioEstimate;
		};
	};
	"/api/digests/{digest_id}/audio/estimate": {
		get: {
			path: {
				digest_id: number;
			};
			query: never;
			body: never;
			response: AudioEstimate;
		};
	};
	"/api/digests/{digest_id}/episodes/{number}/audio": {
		get: {
			path: {
				digest_id: number;
				number: number;
			};
			query: never;
			body: never;
			response: unknown;
		};
		post: {
			path: {
				digest_id: number;
				number: number;
			};
			query: never;
			body: never;
			response: Episode;
		};
	};
	"/api/digests/{digest_id}/audio": {
		post: {
			path: {
				digest_id: number;
			};
			query: never;
			body: never;
			response: Episode[];
		};
	};
	"/api/digests/{digest_id}/episodes/{number}/audio/cancel": {
		post: {
			path: {
				digest_id: number;
				number: number;
			};
			query: never;
			body: never;
			response: null;
		};
	};
	"/api/settings/audio-removal": {
		get: {
			path: never;
			query: {
				days: 0 | 7 | 30 | 91 | 365;
			};
			body: never;
			response: AudioRemoval;
		};
	};
}
