"""Product model matching the Analog Circuit Intelligence Database schema."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, HttpUrl


class CircuitCategory(str, Enum):
    """Supported analog/mixed-signal product categories."""

    LDO = "LDO"
    BUCK = "Buck"
    BOOST = "Boost"
    CHARGE_PUMP = "Charge Pump"
    ADC = "ADC"
    DAC = "DAC"
    COMPARATOR = "Comparator"
    OPAMP = "OpAmp"
    INSTRUMENTATION_AMP = "Instrumentation Amp"
    PLL = "PLL"
    CLOCK = "Clock"
    TIMER = "Timer"
    PWM = "PWM"
    LEVEL_TRANSLATOR = "Level Translator"
    LOGIC = "Logic"
    GPIO_EXPANDER = "GPIO Expander"
    LCD_CONTROLLER = "LCD Controller"
    OLED_DRIVER = "OLED Driver"
    LED_DRIVER = "LED Driver"
    USB_PHY = "USB PHY"
    ETHERNET_PHY = "Ethernet PHY"
    CAN = "CAN"
    RS485 = "RS485"
    RS232 = "RS232"
    PMIC = "PMIC"
    DDR_PHY = "DDR PHY"
    HBM_PHY = "HBM PHY"
    BATTERY_CHARGER = "Battery Charger"
    AUDIO_CODEC = "Audio Codec"
    AFE = "AFE"
    RF_FRONT_END = "RF Front End"
    TOUCH_CONTROLLER = "Touch Controller"
    MOTOR_DRIVER = "Motor Driver"
    UNKNOWN = "Unknown"


CATEGORY_KEYWORDS: dict[CircuitCategory, list[str]] = {
    CircuitCategory.LDO: ["ldo", "linear regulator", "low dropout", "low-dropout"],
    CircuitCategory.BUCK: ["buck", "step-down", "step down"],
    CircuitCategory.BOOST: ["boost", "step-up", "step up"],
    CircuitCategory.CHARGE_PUMP: ["charge pump", "flying capacitor"],
    CircuitCategory.ADC: ["adc", "analog-to-digital", "a/d converter"],
    CircuitCategory.DAC: ["dac", "digital-to-analog", "d/a converter"],
    CircuitCategory.COMPARATOR: ["comparator", "comp "],
    CircuitCategory.OPAMP: ["op amp", "opamp", "operational amplifier"],
    CircuitCategory.INSTRUMENTATION_AMP: ["instrumentation amp", "ina", "instrumentation amplifier"],
    CircuitCategory.PLL: ["pll", "phase-locked loop", "phase locked loop"],
    CircuitCategory.CLOCK: ["clock generator", "clock buffer", "clock tree"],
    CircuitCategory.TIMER: ["timer", "555", "watchdog timer"],
    CircuitCategory.PWM: ["pwm", "pulse width modulation"],
    CircuitCategory.LEVEL_TRANSLATOR: ["level translator", "level shifter", "voltage translator"],
    CircuitCategory.LOGIC: ["logic gate", "flip-flop", "latch", "buffer gate"],
    CircuitCategory.GPIO_EXPANDER: ["gpio expander", "i/o expander", "port expander"],
    CircuitCategory.LCD_CONTROLLER: ["lcd controller", "display controller"],
    CircuitCategory.OLED_DRIVER: ["oled driver", "amoled"],
    CircuitCategory.LED_DRIVER: ["led driver", "backlight driver"],
    CircuitCategory.USB_PHY: ["usb phy", "usb transceiver", "usb 2.0", "usb 3"],
    CircuitCategory.ETHERNET_PHY: ["ethernet phy", "gbe phy", "10/100/1000"],
    CircuitCategory.CAN: ["can transceiver", "can fd", "can bus"],
    CircuitCategory.RS485: ["rs-485", "rs485"],
    CircuitCategory.RS232: ["rs-232", "rs232"],
    CircuitCategory.PMIC: ["pmic", "power management ic"],
    CircuitCategory.DDR_PHY: ["ddr phy", "memory interface"],
    CircuitCategory.HBM_PHY: ["hbm phy", "high bandwidth memory"],
    CircuitCategory.BATTERY_CHARGER: ["battery charger", "charge management"],
    CircuitCategory.AUDIO_CODEC: ["audio codec", "audio adc", "audio dac"],
    CircuitCategory.AFE: ["afe", "analog front end"],
    CircuitCategory.RF_FRONT_END: ["rf front end", "lna", "mixer", "rf transceiver"],
    CircuitCategory.TOUCH_CONTROLLER: ["touch controller", "capacitive touch"],
    CircuitCategory.MOTOR_DRIVER: ["motor driver", "h-bridge", "stepper driver"],
}


def classify_category(text: str) -> CircuitCategory:
    """Classify product category from descriptive text using keyword heuristics."""
    normalized = text.lower()
    for category, keywords in CATEGORY_KEYWORDS.items():
        if any(keyword in normalized for keyword in keywords):
            return category
    return CircuitCategory.UNKNOWN


class ApplicationUseCase(BaseModel):
    """Public application / use-case label linked to a product in the knowledge graph."""

    name: str
    description: str | None = None
    methodology_tags: list[str] = Field(default_factory=list)
    source: str | None = None


class ExternalReference(BaseModel):
    """Link to a public external resource."""

    source: str
    url: HttpUrl | str
    title: str | None = None
    retrieved_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProductBase(BaseModel):
    """Shared product fields."""

    manufacturer: str
    part_number: str
    category: CircuitCategory = CircuitCategory.UNKNOWN
    subcategory: str | None = None
    family: str | None = None
    description: str | None = None
    package: str | None = None
    pins: int | None = None
    voltage_min: float | None = None
    voltage_max: float | None = None
    current_max: float | None = None
    frequency_max: float | None = None
    application: str | None = None
    application_use_cases: list[ApplicationUseCase] = Field(default_factory=list)
    electrical_params: dict[str, Any] = Field(default_factory=dict)
    eval_board_urls: list[HttpUrl | str] = Field(default_factory=list)
    application_note_urls: list[HttpUrl | str] = Field(default_factory=list)
    datasheet_url: HttpUrl | str | None = None
    reference_design_urls: list[HttpUrl | str] = Field(default_factory=list)
    spice_model_urls: list[HttpUrl | str] = Field(default_factory=list)
    ibis_model_urls: list[HttpUrl | str] = Field(default_factory=list)
    pcb_urls: list[HttpUrl | str] = Field(default_factory=list)
    bom_urls: list[HttpUrl | str] = Field(default_factory=list)
    typical_circuit_urls: list[HttpUrl | str] = Field(default_factory=list)
    schematic_urls: list[HttpUrl | str] = Field(default_factory=list)
    image_urls: list[HttpUrl | str] = Field(default_factory=list)
    forum_discussions: list[ExternalReference] = Field(default_factory=list)
    patents: list[ExternalReference] = Field(default_factory=list)
    github_repos: list[ExternalReference] = Field(default_factory=list)
    related_products: list[str] = Field(default_factory=list)
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class ProductCreate(ProductBase):
    """Payload for creating a new product record."""

    pass


class Product(ProductBase):
    """Full product record stored in the database."""

    product_id: UUID = Field(default_factory=uuid4)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    content_hash: str | None = None
    embedding_id: str | None = None

    @property
    def display_name(self) -> str:
        return f"{self.manufacturer} {self.part_number}"

    def to_export_dict(self) -> dict[str, Any]:
        """Serialize for JSON/PostgreSQL export."""
        data = self.model_dump(mode="json")
        data["Product_ID"] = str(self.product_id)
        data["Manufacturer"] = self.manufacturer
        data["Category"] = self.category.value
        data["Subcategory"] = self.subcategory
        data["Package"] = self.package
        data["Pins"] = self.pins
        data["Voltage"] = (
            f"{self.voltage_min}-{self.voltage_max}V"
            if self.voltage_min is not None and self.voltage_max is not None
            else None
        )
        data["Current"] = self.current_max
        data["Frequency"] = self.frequency_max
        data["Application"] = self.application
        data["Datasheet"] = self.datasheet_url
        data["Reference Design"] = self.reference_design_urls
        data["SPICE"] = self.spice_model_urls
        data["IBIS"] = self.ibis_model_urls
        data["PCB"] = self.pcb_urls
        data["BOM"] = self.bom_urls
        data["Typical Circuit"] = self.typical_circuit_urls
        data["Images"] = self.image_urls
        data["Forum Discussions"] = [r.model_dump(mode="json") for r in self.forum_discussions]
        data["Patents"] = [r.model_dump(mode="json") for r in self.patents]
        data["GitHub"] = [r.model_dump(mode="json") for r in self.github_repos]
        data["Related Products"] = self.related_products
        return data


class ProductSearchResult(BaseModel):
    """Search result with optional vector similarity score."""

    product: Product
    score: float | None = None
