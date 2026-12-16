/**
 * halogen NPU provider
 *
 * Registers the NPU models served by the halogen flash server on host `robert`
 * (http://robert.int.kotelett.no:8731) so pi can use them.
 *
 * The server lists its NPU models on /v1/models with `backend: "npu"`, one task
 * each, and each task has its own endpoint:
 *
 *   decider-0.8b          /v1/systemone   decision   -> pi "classifier" model
 *   qwen3-embedding-0.6b  /v1/embeddings  embedding  -> no pi model type
 *   qwen3-reranker-0.6b   /v1/rerank      score      -> no pi model type
 *
 * Pi models come in three types only: chat, image, classifier. Decision models
 * speak the System One wire protocol, which is what pi's classifier calls send,
 * so they register here as classifier models. Embedding and rerank endpoints have
 * no pi model type and are skipped by the discovery below.
 *
 * Classifier models do not appear in /model. They are used from `codemode`
 * scripts (models.getAvailableOfType("classifier") / models.classify()) or by
 * extensions through ctx.modelRegistry.classify(). Enable codemode with
 * "defaultTools": ["+codemode"] in settings.json or `pi --tools +codemode`.
 *
 * Point the extension at another server with HALOGEN_NPU_BASE_URL.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const PROVIDER_ID = "halogen-npu";
const PROVIDER_NAME = "halogen NPU";
const CLASSIFIER_API = "halogen-system-one";
const DEFAULT_BASE_URL = "http://robert.int.kotelett.no:8731/v1";

function baseUrl(): string {
	const configured = process.env.HALOGEN_NPU_BASE_URL?.trim();
	return (configured || DEFAULT_BASE_URL).replace(/\/+$/u, "");
}

interface ModelDefinition {
	type: "classifier";
	id: string;
	name: string;
	api: string;
	provider: string;
	baseUrl: string;
	input: string[];
	cost: { input: number; output: number; cacheRead: number; cacheWrite: number };
	contextWindow: number;
}

function classifierModel(id: string, name: string, contextWindow: number): ModelDefinition {
	return {
		type: "classifier",
		id,
		name,
		api: CLASSIFIER_API,
		provider: PROVIDER_ID,
		baseUrl: baseUrl(),
		input: ["text"],
		cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
		contextWindow,
	};
}

/** Known NPU decision models, used when the server cannot be reached. */
const BASELINE: ModelDefinition[] = [classifierModel("decider-0.8b", "Decider 0.8B (NPU)", 4096)];

function isRecord(value: unknown): value is Record<string, unknown> {
	return typeof value === "object" && value !== null && !Array.isArray(value);
}

function number(value: unknown): number {
	return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

/** bool questions travel as `noul`; everything else passes through unchanged. */
function toWireQuestions(questions: Record<string, any>): Record<string, unknown> {
	const wire: Record<string, unknown> = {};
	for (const [id, question] of Object.entries(questions ?? {})) {
		wire[id] = question?.type === "bool" ? { ...question, type: "noul" } : question;
	}
	return wire;
}

function toAnswers(value: unknown, questions: Record<string, any>): Record<string, unknown> {
	if (!isRecord(value)) throw new Error("halogen NPU returned an unexpected response");
	const answers: Record<string, unknown> = {};
	for (const [id, question] of Object.entries(questions ?? {})) {
		const answer = value[id];
		if (!isRecord(answer)) throw new Error(`halogen NPU did not answer "${id}"`);
		if (question.type === "choice") {
			if (answer.type !== "choice" || typeof answer.choice !== "string")
				throw new Error(`halogen NPU did not return a choice answer for "${id}"`);
			const probabilities = isRecord(answer.probabilities)
				? Object.fromEntries(Object.entries(answer.probabilities).map(([k, v]) => [k, number(v)]))
				: {};
			answers[id] = {
				type: "choice",
				choice: answer.choice,
				probabilities,
				confidence: number(answer.confidence),
			};
		} else if (question.type === "score") {
			if (answer.type !== "score") throw new Error(`halogen NPU did not return a score answer for "${id}"`);
			answers[id] = { type: "score", score: number(answer.score), confidence: number(answer.confidence) };
		} else {
			if (answer.type !== "noul") throw new Error(`halogen NPU did not return a bool answer for "${id}"`);
			answers[id] = { type: "bool", probability: number(answer.noul) };
		}
	}
	return answers;
}

async function classifySystemOne(model: any, context: any, options: any): Promise<any> {
	const output: any = {
		api: model.api,
		provider: model.provider,
		model: model.id,
		answers: {},
		stopReason: "stop",
		timestamp: Date.now(),
	};
	try {
		if (context.images?.length) throw new Error("halogen NPU does not support image input");
		const url = new URL("systemone", `${String(model.baseUrl).replace(/\/+$/u, "")}/`).toString();
		const payload = {
			model: model.id,
			state: context.state ?? {},
			questions: toWireQuestions(context.questions),
		};
		const response = await fetch(url, {
			method: "POST",
			headers: { "content-type": "application/json", ...(options?.headers ?? {}) },
			body: JSON.stringify(payload),
			signal: options?.signal,
		});
		if (!response.ok) throw new Error(`halogen NPU error ${response.status}: ${await response.text()}`);
		const body: unknown = await response.json();
		if (!isRecord(body)) throw new Error("halogen NPU returned an unexpected response");

		const usage = isRecord(body.usage) ? body.usage : undefined;
		if (usage) {
			const input = number(usage.input_tokens);
			const out = number(usage.output_tokens);
			output.usage = {
				input,
				output: out,
				cacheRead: 0,
				cacheWrite: 0,
				totalTokens: input + out,
				cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
			};
		}
		output.answers = toAnswers(body.answers, context.questions);
		return output;
	} catch (error) {
		return {
			...output,
			stopReason: options?.signal?.aborted ? "aborted" : "error",
			errorMessage: error instanceof Error ? error.message : String(error),
		};
	}
}

/** Discover decision models the server currently reports; keep the baseline on failure. */
async function discover(signal?: AbortSignal): Promise<ModelDefinition[]> {
	try {
		const response = await fetch(`${baseUrl()}/models`, { signal });
		if (!response.ok) return BASELINE;
		const body: any = await response.json();
		const found = (Array.isArray(body?.data) ? body.data : [])
			.filter((entry: any) => entry?.task === "decision" && typeof entry?.id === "string")
			.map((entry: any) =>
				classifierModel(entry.id, entry.display_name ?? entry.id, number(entry.context_length) || 4096),
			);
		return found.length > 0 ? found : BASELINE;
	} catch {
		return BASELINE;
	}
}

export default function halogenNpuProvider(pi: ExtensionAPI) {
	pi.registerProvider(PROVIDER_ID, {
		name: PROVIDER_NAME,
		baseUrl: baseUrl(),
		// The server is on the LAN and needs no key; pi only needs to know the
		// provider is authenticated.
		apiKey: "none",
		models: BASELINE as any,
		classifiers: { [CLASSIFIER_API]: { classify: classifySystemOne } } as any,
		refreshModels: async (context: any) => discover(context?.signal),
	});
}
