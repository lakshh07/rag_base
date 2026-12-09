from typing import Annotated

from pydantic import StringConstraints

MetadataKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_]{1,64}$")]
MetadataValue = str | int | bool
Metadata = dict[MetadataKey, MetadataValue]
