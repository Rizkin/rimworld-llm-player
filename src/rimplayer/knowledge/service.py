"""Knowledge service facade — load once, retrieve, build context, status, reload."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any, Protocol

from rimplayer.knowledge.context import KnowledgeContext, KnowledgeContextBuilder
from rimplayer.knowledge.diagnostics import (
    empty_diagnostics,
    resolve_kb_root,
    resolve_snapshot_dir,
)
from rimplayer.knowledge.loader import KnowledgeCorpusLoader
from rimplayer.knowledge.models import (
    KnowledgeBundle,
    KnowledgeCard,
    KnowledgeLayer,
    KnowledgeQueryContext,
    KnowledgeStatus,
    LoaderDiagnostics,
    SourceReference,
)
from rimplayer.knowledge.retriever import KnowledgeRetriever

FailureReporter = Callable[[str, BaseException, dict[str, Any]], None]


class _LoaderProto(Protocol):
    def load(self) -> tuple[list[KnowledgeCard], list[SourceReference], LoaderDiagnostics]: ...


class _RetrieverProto(Protocol):
    def retrieve(self, context: KnowledgeQueryContext, *, top_k: int = 12) -> KnowledgeBundle: ...


class _BuilderProto(Protocol):
    def build(
        self,
        bundle: KnowledgeBundle,
        layer: KnowledgeLayer,
        max_chars: int,
    ) -> KnowledgeContext: ...


class KnowledgeService:
    """Loads corpus once, retrieves deterministically, builds hard-budgeted context.

    No network. Reload only on explicit ``reload()``. Dependencies are injectable so
    unit tests do not require finished loader/retriever/builder implementations.
    """

    def __init__(
        self,
        settings: Any | None = None,
        *,
        loader: _LoaderProto | None = None,
        retriever: _RetrieverProto | None = None,
        context_builder: _BuilderProto | None = None,
        kb_root: Any | None = None,
        snapshot_dir: Any | None = None,
        auto_load: bool = False,
        on_failure: FailureReporter | None = None,
    ) -> None:
        self._settings = settings
        self._loader = loader
        self._retriever = retriever
        self._retriever_injected = retriever is not None
        self._builder = context_builder
        self._kb_root_override = kb_root
        self._snapshot_dir_override = snapshot_dir
        self._on_failure = on_failure

        self._loaded = False
        self._load_error: str | None = None
        self._cards: list[KnowledgeCard] = []
        self._sources: list[SourceReference] = []
        self._diagnostics: LoaderDiagnostics = empty_diagnostics()

        if auto_load:
            self.reload()

    @property
    def cards(self) -> list[KnowledgeCard]:
        return self._cards

    @property
    def sources(self) -> list[SourceReference]:
        return self._sources

    @property
    def load_error(self) -> str | None:
        return self._load_error

    def set_failure_reporter(self, reporter: FailureReporter | None) -> None:
        self._on_failure = reporter

    def _report(
        self,
        category: str,
        exc: BaseException,
        *,
        correlation: dict[str, Any] | None = None,
    ) -> None:
        if self._on_failure is None:
            return
        try:
            self._on_failure(category, exc, correlation or {})
        except Exception:  # noqa: BLE001 — failure reporting must not cascade
            pass

    def _mode(self) -> str:
        if self._settings is None:
            return "shadow"
        mode = getattr(self._settings, "kb_mode", "shadow")
        return str(getattr(mode, "value", mode))

    def _top_k_default(self) -> int:
        if self._settings is None:
            return 12
        return int(getattr(self._settings, "kb_top_k", 12) or 12)

    def _kb_root_str(self) -> str | None:
        try:
            return str(resolve_kb_root(self._settings, self._kb_root_override))
        except OSError:
            return None

    def _snapshot_dir_str(self) -> str | None:
        try:
            return str(resolve_snapshot_dir(self._settings, self._snapshot_dir_override))
        except OSError:
            return None

    def _wire_retriever(self) -> None:
        """Attach loaded corpus to the retriever.

        Prefer ``set_corpus`` / ``bind`` / mutable ``.cards``. If no retriever was
        injected, construct ``KnowledgeRetriever(cards=...)`` (Agent B API).
        """
        fingerprint = self._diagnostics.fingerprint
        if not self._retriever_injected:
            self._retriever = KnowledgeRetriever(
                self._cards,
                corpus_fingerprint=fingerprint,
            )
            return

        retriever: Any = self._retriever
        if hasattr(retriever, "set_corpus"):
            retriever.set_corpus(
                self._cards,
                self._sources,
                corpus_fingerprint=fingerprint,
            )
            return
        if hasattr(retriever, "bind"):
            retriever.bind(self._cards, self._sources)
            return
        if hasattr(retriever, "cards"):
            retriever.cards = self._cards
        if hasattr(retriever, "sources"):
            retriever.sources = self._sources
        if hasattr(retriever, "corpus_fingerprint"):
            retriever.corpus_fingerprint = fingerprint

    def reload(self) -> None:
        """Explicit reload. Does not run on every game tick."""
        self._load_error = None
        try:
            loader: _LoaderProto
            if self._loader is not None:
                loader = self._loader
            else:
                root = resolve_kb_root(self._settings, self._kb_root_override)
                loader = KnowledgeCorpusLoader(root)
            cards, sources, diagnostics = loader.load()
            self._cards = list(cards)
            self._sources = list(sources)
            self._diagnostics = diagnostics
            self._wire_retriever()
            self._loaded = True
            if diagnostics.invalid_records:
                self._report(
                    "KB_INVALID_RECORD",
                    RuntimeError(f"invalid_records={diagnostics.invalid_records}"),
                    correlation={"fingerprint": diagnostics.fingerprint},
                )
            if diagnostics.invalid_source_refs:
                self._report(
                    "KB_SOURCE_REFERENCE_MISSING",
                    RuntimeError(f"invalid_source_refs={diagnostics.invalid_source_refs}"),
                    correlation={"fingerprint": diagnostics.fingerprint},
                )
        except NotImplementedError as exc:
            self._loaded = False
            self._load_error = f"dependency_unimplemented: {exc}"
            self._cards = []
            self._sources = []
            self._diagnostics = empty_diagnostics()
            self._report("KB_LOAD_FAILED", exc)
        except Exception as exc:  # noqa: BLE001 — degrade gracefully; planners must continue
            self._loaded = False
            self._load_error = f"{type(exc).__name__}: {exc}"
            self._cards = []
            self._sources = []
            self._diagnostics = empty_diagnostics()
            self._report("KB_LOAD_FAILED", exc)

    def _ensure_loaded(self) -> None:
        if not self._loaded and self._load_error is None:
            self.reload()

    def retrieve(
        self,
        context: KnowledgeQueryContext,
        *,
        top_k: int | None = None,
    ) -> KnowledgeBundle:
        """Retrieve a knowledge bundle. OFF mode and load failures yield an empty bundle."""
        if self._mode() == "off":
            return KnowledgeBundle(query=context, retrieval_id=str(uuid.uuid4()))

        self._ensure_loaded()
        if not self._loaded or self._retriever is None:
            return KnowledgeBundle(
                query=context,
                corpus_fingerprint=self._diagnostics.fingerprint,
                retrieval_id=str(uuid.uuid4()),
            )

        k = self._top_k_default() if top_k is None else top_k
        try:
            bundle = self._retriever.retrieve(context, top_k=k)
        except NotImplementedError as exc:
            self._report(
                "KB_RETRIEVAL_FAILED",
                exc,
                correlation={"layer": context.layer.value},
            )
            return KnowledgeBundle(
                query=context,
                corpus_fingerprint=self._diagnostics.fingerprint,
                retrieval_id=str(uuid.uuid4()),
            )
        except Exception as exc:  # noqa: BLE001
            self._report(
                "KB_RETRIEVAL_FAILED",
                exc,
                correlation={"layer": context.layer.value},
            )
            return KnowledgeBundle(
                query=context,
                corpus_fingerprint=self._diagnostics.fingerprint,
                retrieval_id=str(uuid.uuid4()),
            )

        if bundle.corpus_fingerprint is None:
            bundle = bundle.model_copy(
                update={"corpus_fingerprint": self._diagnostics.fingerprint}
            )
        if bundle.retrieval_id is None:
            bundle = bundle.model_copy(update={"retrieval_id": str(uuid.uuid4())})
        if bundle.query is None:
            bundle = bundle.model_copy(update={"query": context})
        return bundle

    def build_context(self, bundle: KnowledgeBundle, *, max_chars: int) -> str:
        """Build hard-budgeted reference text. Failures return empty string."""
        layer = (
            bundle.query.layer
            if bundle.query is not None
            else KnowledgeLayer.COMMANDER
        )
        try:
            if self._builder is not None:
                builder: _BuilderProto = self._builder
            else:
                default_builder = KnowledgeContextBuilder()
                if self._cards:
                    default_builder.register_cards(self._cards)
                builder = default_builder
            result = builder.build(bundle, layer, max_chars)
        except NotImplementedError as exc:
            self._report(
                "KB_CONTEXT_BUILD_FAILED",
                exc,
                correlation={
                    "layer": layer.value,
                    "retrieval_id": bundle.retrieval_id,
                    "fingerprint": bundle.corpus_fingerprint,
                },
            )
            return ""
        except Exception as exc:  # noqa: BLE001
            self._report(
                "KB_CONTEXT_BUILD_FAILED",
                exc,
                correlation={
                    "layer": layer.value,
                    "retrieval_id": bundle.retrieval_id,
                    "fingerprint": bundle.corpus_fingerprint,
                },
            )
            return ""
        text = getattr(result, "text", None)
        if isinstance(text, str):
            return text
        return str(result) if result is not None else ""

    def status(self) -> KnowledgeStatus:
        if not self._loaded and self._load_error is None and self._loader is not None:
            # Reflect injected loader state without forcing a failing default stub load
            # when the caller only wants status after an explicit reload.
            pass
        return KnowledgeStatus(
            mode=self._mode(),
            loaded=self._loaded,
            kb_root=self._kb_root_str(),
            snapshot_dir=self._snapshot_dir_str(),
            card_count=len(self._cards) if self._loaded else 0,
            source_count=len(self._sources) if self._loaded else 0,
            corpus_fingerprint=self._diagnostics.fingerprint if self._loaded else None,
            diagnostics=self._diagnostics if self._loaded else empty_diagnostics(),
        )
