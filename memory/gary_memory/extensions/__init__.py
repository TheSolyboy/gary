"""
Hindsight Extensions System.

Extensions allow customizing and extending Hindsight behavior without modifying core code.
Extensions are loaded via environment variables pointing to implementation classes.

Example:
    GARY_MEMORY_OPERATION_VALIDATOR_EXTENSION=mypackage.validators:MyValidator
    GARY_MEMORY_OPERATION_VALIDATOR_MAX_RETRIES=3

    GARY_MEMORY_HTTP_EXTENSION=mypackage.http:MyHttpExtension
    GARY_MEMORY_HTTP_SOME_CONFIG=value

Extensions receive an ExtensionContext that provides a controlled API for interacting
with the system (e.g., running migrations for tenant schemas).

This package exports the extension *interfaces* only. Concrete implementations —
including the ones bundled under ``gary_memory.extensions.builtin`` — are
imported by path at load time, so importing this package never pulls in an
implementation's dependencies. Extensions distributed outside the server live in
``hindsight-extensions/`` in the repository.
"""

from gary_memory.extensions.bank_tables import BankScopedTable
from gary_memory.extensions.base import Extension
from gary_memory.extensions.context import DefaultExtensionContext, ExtensionContext
from gary_memory.extensions.http import HttpExtension
from gary_memory.extensions.llm_request import (
    LLMRequestExtension,
    LLMRequestOverrides,
    LLMRequestRefused,
    LLMRequestTarget,
)
from gary_memory.extensions.loader import load_extension
from gary_memory.extensions.mcp import MCPExtension
from gary_memory.extensions.memory_defense import (
    DefenseAction,
    DefenseDecision,
    DefensePolicy,
    MemoryDefenseExtension,
    PolicyRule,
    apply_redaction,
    parse_policy,
)
from gary_memory.extensions.model_call import ModelCall, ModelCallExtension, OperationRun
from gary_memory.extensions.operation_validator import (
    # Bank Management operations
    BankListContext,
    BankListResult,
    BankListScope,
    BankReadContext,
    BankReadOperation,
    BankWriteContext,
    BankWriteOperation,
    # Consolidation operation
    ConsolidateContext,
    ConsolidateResult,
    ConsolidationActionsContext,
    CreateBankContext,
    CreateKnowledgeBankContext,
    # File Conversion
    FileConvertResult,
    # Transfer imports
    ImportArchiveDocument,
    ImportContext,
    KnowledgeBankDeleteResult,
    KnowledgeBankIngestResult,
    KnowledgeBankListContext,
    KnowledgeBankReadContext,
    KnowledgeBankReadOperation,
    KnowledgeBankSearchResult,
    KnowledgeBankWriteContext,
    KnowledgeBankWriteOperation,
    # Memory curation
    MemoryCurationAction,
    # Memory review
    MemoryReview,
    MemoryUpdateContext,
    MemoryUpdateResult,
    MentalModelCandidateContext,
    # Mental Model operations
    MentalModelGetContext,
    MentalModelGetResult,
    MentalModelRefreshContext,
    MentalModelRefreshResult,
    # Core operations
    OperationValidationError,
    OperationValidatorExtension,
    PrecheckContext,
    PrecheckOperation,
    RecallContext,
    RecallResult,
    ReflectContext,
    ReflectResultContext,
    RetainAttachmentInfo,
    RetainContext,
    RetainFactsContext,
    RetainResult,
    RetainSource,
    ReviewedConsolidationAction,
    ReviewedFact,
    TagScopeContext,
    ValidationResult,
)
from gary_memory.extensions.tenant import (
    AuthenticationError,
    Tenant,
    TenantContext,
    TenantExtension,
)
from gary_memory.models import RequestContext
from gary_memory.worker.exceptions import DeferOperation

__all__ = [
    # Base
    "Extension",
    "BankScopedTable",
    "load_extension",
    # Context
    "ExtensionContext",
    "DefaultExtensionContext",
    # HTTP Extension
    "HttpExtension",
    # MCP Extension
    "MCPExtension",
    # LLM Request Extension
    "LLMRequestExtension",
    "LLMRequestOverrides",
    "LLMRequestRefused",
    "LLMRequestTarget",
    # Model Call Extension
    "ModelCall",
    "ModelCallExtension",
    "OperationRun",
    # Operation Validator - Core
    "DeferOperation",
    "OperationValidationError",
    "OperationValidatorExtension",
    "PrecheckContext",
    "PrecheckOperation",
    "RecallContext",
    "RecallResult",
    "ReflectContext",
    "ReflectResultContext",
    "RetainAttachmentInfo",
    "RetainContext",
    "RetainResult",
    "RetainSource",
    "ImportArchiveDocument",
    "ImportContext",
    "ValidationResult",
    # Operation Validator - Bank Management
    "BankListContext",
    "BankListResult",
    "BankListScope",
    "BankReadContext",
    "BankReadOperation",
    "BankWriteContext",
    "BankWriteOperation",
    "TagScopeContext",
    "CreateBankContext",
    "CreateKnowledgeBankContext",
    "KnowledgeBankDeleteResult",
    "KnowledgeBankIngestResult",
    "KnowledgeBankListContext",
    "KnowledgeBankReadContext",
    "KnowledgeBankReadOperation",
    "KnowledgeBankSearchResult",
    "KnowledgeBankWriteContext",
    "KnowledgeBankWriteOperation",
    # Operation Validator - Consolidation
    "ConsolidateContext",
    "ConsolidateResult",
    "ConsolidationActionsContext",
    "MemoryReview",
    "RetainFactsContext",
    "ReviewedConsolidationAction",
    "ReviewedFact",
    # Operation Validator - File Conversion
    "FileConvertResult",
    # Operation Validator - Memory curation
    "MemoryCurationAction",
    "MemoryUpdateContext",
    "MemoryUpdateResult",
    # Operation Validator - Mental Model
    "MentalModelGetContext",
    "MentalModelGetResult",
    "MentalModelCandidateContext",
    "MentalModelRefreshContext",
    "MentalModelRefreshResult",
    # Tenant/Auth
    "AuthenticationError",
    "RequestContext",
    "Tenant",
    "TenantContext",
    "TenantExtension",
    # Memory Defense
    "DefenseAction",
    "DefenseDecision",
    "DefensePolicy",
    "MemoryDefenseExtension",
    "PolicyRule",
    "apply_redaction",
    "parse_policy",
]
