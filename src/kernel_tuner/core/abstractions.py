from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional, Union
from enum import Enum


class ParamType(Enum):
    BOOT = "boot"
    SYSCTL = "sysctl"
    SYSFS = "sysfs"


class BaseInjector(ABC):
    """
    Abstract base class for remote parameter injection.
    Handles OS-specific differences (like Grub config) and connection management.
    """

    @abstractmethod
    def connect(self) -> bool:
        """Establish connection to the target machine."""
        pass

    @abstractmethod
    def disconnect(self):
        """Close connection."""
        pass

    @abstractmethod
    def check_alive(self) -> bool:
        """Check if target is reachable."""
        pass

    @abstractmethod
    def apply_boot_params(self, params: Dict[str, Any]) -> bool:
        """
        Update boot parameters (e.g., /etc/default/grub).
        Requires reboot to take effect.
        """
        pass

    @abstractmethod
    def apply_sysctl_params(self, params: Dict[str, Any]) -> bool:
        """
        Apply runtime sysctl parameters (e.g., sysctl -w).
        Immediate effect.
        """
        pass

    @abstractmethod
    def apply_sysfs_params(self, params: Dict[str, Any]) -> bool:
        """
        Apply runtime sysfs parameters (e.g., echo val > /sys/...).
        Immediate effect.
        """
        pass

    @abstractmethod
    def reboot_and_wait(self, timeout: int = 300) -> bool:
        """Reboot the target and wait for it to come back online."""
        pass

    @abstractmethod
    def get_system_info(self) -> Dict[str, str]:
        """Return OS version, kernel version, etc."""
        pass


class BaseStrategy(ABC):
    """
    Abstract base class for parameter selection strategies.
    Supports both Numerical Optimizers (TPE/Bayes) and LLM-based agents.
    """

    @abstractmethod
    def initialize(
        self, search_space: Dict[str, Any], history: Optional[List[Dict]] = None
    ):
        """Initialize the strategy with a search space and optional history."""
        pass

    @abstractmethod
    def suggest_params(self, context: Optional[Dict] = None) -> Dict[str, Any]:
        """
        Suggest a new set of parameters to try.
        Context can contain current state or LLM prompt additions.
        """
        pass

    @abstractmethod
    def report_result(self, params: Dict[str, Any], metrics: Dict[str, float]):
        """
        Feedback loop: report how the suggested parameters performed.
        """
        pass

    @abstractmethod
    def save_state(self, path: str):
        """Save strategy state (e.g. model weights, history)."""
        pass

    @abstractmethod
    def load_state(self, path: str):
        """Load strategy state."""
        pass
