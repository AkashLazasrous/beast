# Scan interface mapping

Requirement 14: the service clock starts on the date the letter was scanned.

| Source | Target | Rule |
|---|---|---|
| ref | External_Ref__c | copy |
| batchId | Batch__c | copy |
| amount (pence) | Amount__c | copy |
| channel | Origin | POST becomes Letter |
| postcode | Postal_Code__c | copy |
| notes | Summary__c | copy |
| none | Clock_Start__c | today |
